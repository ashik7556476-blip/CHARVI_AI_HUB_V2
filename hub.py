"""CHARVI Agent Hub — background agents, job queue, daily scheduler.

Design rules
- Credentials are NEVER social-media passwords. Only OAuth refresh tokens / API
  tokens are stored, encrypted (Fernet, key derived from APP_SECRET).
- Everything runs in background worker threads; the owner is "called" when a job
  finishes (notification list polled by the dashboard).
- Core logic has no FastAPI dependency so it can be tested with MemoryStore.
"""
import base64, hashlib, json, mimetypes, os, re, shutil, subprocess, tempfile
import threading, time, traceback, urllib.parse, urllib.request, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA_DIR = Path(os.getenv("HUB_DATA_DIR", str(Path(__file__).resolve().parent / "hub_data")))
UPLOAD_DIR = DATA_DIR / "uploads"
OUTPUT_DIR = DATA_DIR / "outputs"
MAX_UPLOAD_BYTES = int(os.getenv("HUB_MAX_UPLOAD_MB", "40")) * 1024 * 1024
WORKERS = int(os.getenv("HUB_WORKERS", "2"))
RETRY_BASE_SEC = int(os.getenv("HUB_RETRY_BASE_SEC", "30"))


def utcnow():
    return datetime.now(timezone.utc)


# ───────────────────────── storage ─────────────────────────
class MemoryStore:
    """Minimal in-memory store (tests). Mongo version below has the same API."""
    def __init__(self):
        self.jobs, self.schedules, self.vault = {}, {}, {}
        self.lock = threading.Lock()

    def add_job(self, job):
        with self.lock: self.jobs[job["id"]] = job

    def claim_job(self):
        with self.lock:
            t = utcnow()
            for j in sorted(self.jobs.values(), key=lambda x: x["created_at"]):
                if j["status"] == "queued" and (j.get("not_before") is None or j["not_before"] <= t):
                    j["status"] = "running"; j["started_at"] = utcnow(); return dict(j)
        return None

    def update_job(self, jid, **fields):
        with self.lock: self.jobs[jid].update(fields)

    def get_job(self, jid):
        with self.lock: return dict(self.jobs[jid]) if jid in self.jobs else None

    def list_jobs(self, limit=50):
        with self.lock:
            return sorted((dict(j) for j in self.jobs.values()), key=lambda x: x["created_at"], reverse=True)[:limit]

    def pending_notifications(self):
        with self.lock:
            return [dict(j) for j in self.jobs.values() if j["status"] in ("done", "failed") and not j.get("acked")]

    def ack(self, jid):
        with self.lock:
            if jid in self.jobs: self.jobs[jid]["acked"] = True

    def cancel_job(self, jid):
        with self.lock:
            j = self.jobs.get(jid)
            if j and j["status"] == "queued":
                j.update(status="cancelled", finished_at=utcnow(), acked=True); return True
        return False

    def reset_running(self):
        with self.lock:
            for j in self.jobs.values():
                if j["status"] == "running": j["status"] = "queued"

    def add_schedule(self, s):
        with self.lock: self.schedules[s["id"]] = s

    def list_schedules(self):
        with self.lock: return [dict(s) for s in self.schedules.values()]

    def update_schedule(self, sid, **f):
        with self.lock:
            if sid in self.schedules: self.schedules[sid].update(f)

    def delete_schedule(self, sid):
        with self.lock: return self.schedules.pop(sid, None) is not None

    def vault_set(self, name, enc):
        with self.lock: self.vault[name] = enc

    def vault_get(self, name):
        with self.lock: return self.vault.get(name)

    def vault_names(self):
        with self.lock: return sorted(self.vault)

    def vault_delete(self, name):
        with self.lock: return self.vault.pop(name, None) is not None


class MongoStore:
    def __init__(self, db):
        from pymongo import ReturnDocument
        self._rd = ReturnDocument
        self.j, self.s, self.v = db["hub_jobs"], db["hub_schedules"], db["hub_vault"]
        self.j.create_index("id", unique=True); self.j.create_index([("status", 1), ("created_at", 1)])
        self.s.create_index("id", unique=True); self.v.create_index("name", unique=True)

    @staticmethod
    def _clean(d):
        if d: d.pop("_id", None)
        return d

    def add_job(self, job): self.j.insert_one(dict(job))

    def claim_job(self):
        return self._clean(self.j.find_one_and_update(
            {"status": "queued", "$or": [{"not_before": None}, {"not_before": {"$lte": utcnow()}}]}, {"$set": {"status": "running", "started_at": utcnow()}},
            sort=[("created_at", 1)], return_document=self._rd.AFTER))

    def update_job(self, jid, **f): self.j.update_one({"id": jid}, {"$set": f})
    def get_job(self, jid): return self._clean(self.j.find_one({"id": jid}))
    def list_jobs(self, limit=50): return [self._clean(x) for x in self.j.find().sort("created_at", -1).limit(limit)]
    def pending_notifications(self):
        return [self._clean(x) for x in self.j.find({"status": {"$in": ["done", "failed"]}, "acked": {"$ne": True}})]
    def ack(self, jid): self.j.update_one({"id": jid}, {"$set": {"acked": True}})
    def cancel_job(self, jid):
        return self.j.update_one({"id": jid, "status": "queued"},
                                 {"$set": {"status": "cancelled", "finished_at": utcnow(), "acked": True}}).modified_count > 0
    def reset_running(self): self.j.update_many({"status": "running"}, {"$set": {"status": "queued"}})
    def add_schedule(self, s): self.s.insert_one(dict(s))
    def list_schedules(self): return [self._clean(x) for x in self.s.find()]
    def update_schedule(self, sid, **f): self.s.update_one({"id": sid}, {"$set": f})
    def delete_schedule(self, sid): return self.s.delete_one({"id": sid}).deleted_count > 0
    def vault_set(self, name, enc): self.v.update_one({"name": name}, {"$set": {"name": name, "enc": enc}}, upsert=True)
    def vault_get(self, name):
        r = self.v.find_one({"name": name}); return r["enc"] if r else None
    def vault_names(self): return sorted(x["name"] for x in self.v.find({}, {"name": 1}))
    def vault_delete(self, name): return self.v.delete_one({"name": name}).deleted_count > 0


# ───────────────────────── vault ─────────────────────────
ALLOWED_SECRETS = {
    "youtube_client_id", "youtube_client_secret", "youtube_refresh_token",
    "github_token", "gemini_api_key",
}


class Vault:
    def __init__(self, store, app_secret):
        from cryptography.fernet import Fernet
        key = base64.urlsafe_b64encode(hashlib.sha256(("hub-vault:" + app_secret).encode()).digest())
        self._f = Fernet(key); self.store = store

    def set(self, name, value):
        if name not in ALLOWED_SECRETS:
            raise ValueError("অনুমোদিত নয়। অনুমোদিত নাম: " + ", ".join(sorted(ALLOWED_SECRETS)))
        if not value or len(value) > 4000:
            raise ValueError("মান খালি বা খুব বড়")
        self.store.vault_set(name, self._f.encrypt(value.encode()).decode())

    def get(self, name, env_fallback=""):
        enc = self.store.vault_get(name)
        if enc:
            try: return self._f.decrypt(enc.encode()).decode()
            except Exception: return ""
        return os.getenv(env_fallback, "").strip() if env_fallback else ""

    def names(self): return self.store.vault_names()
    def delete(self, name): return self.store.vault_delete(name)


# ───────────────────────── helpers ─────────────────────────
def http_json(url, method="GET", payload=None, headers=None, timeout=60):
    data = json.dumps(payload).encode() if payload is not None else None
    h = {"User-Agent": "CHARVI-Hub", **(headers or {})}
    if data is not None: h.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode() or "{}"
            return json.loads(body)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code} {url.split('?')[0]}: {e.read().decode()[:300]}")


def safe_name(name, default="file"):
    name = os.path.basename(name or default)
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip(".-") or default
    return name[:100]


def slug(text, default="item"):
    return (re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:50]) or default


def save_upload(filename, raw: bytes):
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValueError(f"ফাইল {MAX_UPLOAD_BYTES // (1024*1024)}MB-এর বেশি")
    if not raw:
        raise ValueError("ফাইল খালি")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    fid = uuid.uuid4().hex[:12]
    path = UPLOAD_DIR / f"{fid}-{safe_name(filename)}"
    path.write_bytes(raw)
    return {"file_id": path.name, "size": len(raw)}


def resolve_upload(file_id):
    p = (UPLOAD_DIR / os.path.basename(file_id or "")).resolve()
    if UPLOAD_DIR.resolve() not in p.parents or not p.is_file():
        raise ValueError("আপলোড করা ফাইল পাওয়া যায়নি")
    return p


# smart destination folders by extension
FOLDER_RULES = [
    ({".blend", ".blend1"}, "blender"),
    ({".md", ".pdf", ".docx", ".txt"}, "docs"),
    ({".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}, "assets/images"),
    ({".mp4", ".mov", ".webm", ".mkv"}, "assets/video"),
    ({".mp3", ".wav", ".ogg"}, "assets/audio"),
    ({".py", ".kt", ".js", ".ts", ".html", ".css", ".json", ".yml", ".yaml"}, "src"),
    ({".csv", ".xlsx"}, "data"),
]


def smart_path(filename):
    ext = Path(filename).suffix.lower()
    for exts, folder in FOLDER_RULES:
        if ext in exts: return f"{folder}/{safe_name(filename)}"
    return f"misc/{safe_name(filename)}"


# ───────────────────────── agents ─────────────────────────
class Ctx:
    def __init__(self, hub, job_id):
        self.hub, self.job_id = hub, job_id

    def log(self, msg):
        job = self.hub.store.get_job(self.job_id) or {}
        logs = (job.get("logs") or [])[-60:] + [f"{utcnow().strftime('%H:%M:%S')} {msg}"]
        self.hub.store.update_job(self.job_id, logs=logs)

    def secret(self, name, env=""): return self.hub.vault.get(name, env)


def gemini(ctx, prompt, json_mode=False, search=False):
    key = ctx.secret("gemini_api_key", "GEMINI_API_KEY")
    if not key: raise RuntimeError("GEMINI_API_KEY সেট করা নেই")
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    body = {"contents": [{"parts": [{"text": prompt}]}]}
    if search: body["tools"] = [{"google_search": {}}]
    elif json_mode: body["generationConfig"] = {"responseMimeType": "application/json"}
    data = http_json(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                     "POST", body, {"x-goog-api-key": key}, timeout=90)
    try:
        text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"]).strip()
    except (KeyError, IndexError, TypeError):
        text = ""
    if not text: raise RuntimeError("Gemini খালি উত্তর দিয়েছে")
    return text


def parse_json_text(text):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    return json.loads(text)


def github_put(ctx, repo_path, raw: bytes, message):
    token = ctx.secret("github_token", "GITHUB_TOKEN")
    repo = os.getenv("GITHUB_REPO", "").strip()
    branch = os.getenv("GITHUB_BRANCH", "main").strip()
    if not token or not repo: raise RuntimeError("GITHUB_TOKEN ও GITHUB_REPO সেট করা নেই")
    if ".." in repo_path.split("/") or repo_path.startswith("/"):
        raise ValueError("অবৈধ repo path")
    url = f"https://api.github.com/repos/{repo}/contents/{urllib.parse.quote(repo_path)}"
    hdr = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    sha = None
    try:
        sha = http_json(url + f"?ref={branch}", headers=hdr).get("sha")
    except RuntimeError as e:
        if "HTTP 404" not in str(e): raise
    payload = {"message": message, "content": base64.b64encode(raw).decode(), "branch": branch}
    if sha: payload["sha"] = sha
    res = http_json(url, "PUT", payload, hdr, timeout=120)
    return res.get("content", {}).get("html_url", repo_path)


def agent_git_upload(ctx, p):
    """Upload a previously uploaded file (or text) to GitHub. path optional → smart folder."""
    if p.get("file_id"):
        f = resolve_upload(p["file_id"]); raw = f.read_bytes()
        name = re.sub(r"^[0-9a-f]{12}-", "", f.name)
    elif p.get("text") is not None:
        raw = str(p["text"]).encode(); name = safe_name(p.get("name"), "note.md")
    else:
        raise ValueError("file_id অথবা text দিন")
    dest = p.get("path") or smart_path(name)
    ctx.log(f"GitHub-এ আপলোড: {dest}")
    url = github_put(ctx, dest, raw, p.get("message") or f"Add {dest} via CHARVI hub")
    return {"url": url, "path": dest}


def agent_blender(ctx, p):
    """Validate .blend, optional preview render if Blender installed, then upload."""
    f = resolve_upload(p["file_id"]); raw = f.read_bytes()
    if raw[:7] != b"BLENDER" and raw[:2] != b"\x1f\x8b":  # plain or gzip-compressed .blend
        raise ValueError("এটি বৈধ .blend ফাইল নয়")
    name = re.sub(r"^[0-9a-f]{12}-", "", f.name)
    result = {}
    blender = shutil.which("blender")
    if blender and p.get("render_preview", True):
        ctx.log("Blender দিয়ে প্রিভিউ রেন্ডার হচ্ছে")
        out = Path(tempfile.mkdtemp()) / "preview"
        r = subprocess.run([blender, "-b", str(f), "-o", str(out) + "#", "-F", "PNG", "-f", "1"],
                           capture_output=True, timeout=600)
        png = next(out.parent.glob("preview*.png"), None)
        if r.returncode == 0 and png:
            result["preview"] = github_put(ctx, f"blender/previews/{Path(name).stem}.png", png.read_bytes(),
                                           f"Add preview for {name}")
    else:
        ctx.log("Blender ইনস্টল নেই — প্রিভিউ ছাড়াই আপলোড")
    result["file"] = github_put(ctx, f"blender/{safe_name(name)}", raw, p.get("message") or f"Add {name}")
    return result


def agent_report(ctx, p):
    """Write a report with Gemini (or use given text) and commit it to reports/."""
    topic = (p.get("topic") or "").strip()
    text = p.get("text")
    if not text:
        if not topic: raise ValueError("topic অথবা text দিন")
        ctx.log("রিপোর্ট লেখা হচ্ছে")
        text = gemini(ctx, f"নিচের বিষয়ে বাংলায় একটি পরিষ্কার Markdown রিপোর্ট লেখো (সারসংক্ষেপ, মূল তথ্য, পরবর্তী ধাপ):\n{topic}")
    path = f"reports/{utcnow().strftime('%Y-%m-%d')}-{slug(topic or p.get('name'), 'report')}.md"
    return {"url": github_put(ctx, path, text.encode(), f"Add report {path}"), "path": path}


def agent_content_planner(ctx, p):
    niche = p.get("niche") or "general"
    lang = p.get("language") or "English"
    if lang.lower().startswith("beng"):
        ctx.log("সতর্কতা: ffmpeg-এ বাংলা যুক্তাক্ষর ভাঙা দেখাতে পারে; ইংরেজি নিরাপদ")
    ctx.log("আইডিয়া ও স্ক্রিপ্ট তৈরি হচ্ছে")
    prompt = (
        f"You plan one short vertical video (about 30s) for the niche '{niche}', language {lang}. "
        "Use current trends if search is available. Return ONLY JSON with keys: "
        "title (<=90 chars), description, tags (array of <=10 strings), "
        "scenes (array of 5-7 short on-screen text lines, each <=70 chars). "
        "Original content only; no copyrighted material, no misleading claims.")
    try: text = gemini(ctx, prompt, search=True)
    except RuntimeError: text = gemini(ctx, prompt, json_mode=True)
    plan = parse_json_text(text)
    if not plan.get("scenes") or not plan.get("title"): raise RuntimeError("পরিকল্পনা অসম্পূর্ণ")
    plan["scenes"] = [str(s)[:90] for s in plan["scenes"]][:8]
    return plan


FONT_CANDIDATES = [
    os.getenv("HUB_FONT_PATH", ""),
    str(Path(__file__).resolve().parent / "fonts" / "video.ttf"),
    "/usr/share/fonts/truetype/noto/NotoSansBengali-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansBengali-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]
PALETTE = ["0x1b1f3b", "0x0f4c5c", "0x5f0f40", "0x1e3d2f", "0x3d1e6d", "0x7a2e0e"]


def render_video(scenes, out_path, per_scene=4, font=None):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg: raise RuntimeError("সার্ভারে ffmpeg নেই")
    font = font or next((f for f in FONT_CANDIDATES if os.path.exists(f)), None)
    if not font: raise RuntimeError("সার্ভারে ফন্ট পাওয়া যায়নি")
    tmp = Path(tempfile.mkdtemp()); clips = []
    for i, line in enumerate(scenes):
        tf = tmp / f"t{i}.txt"; tf.write_text(re.sub(r"(.{1,22})(\s+|$)", r"\1\n", line).strip(), encoding="utf-8")
        clip = tmp / f"c{i}.mp4"
        vf = (f"drawtext=fontfile={font}:textfile={tf}:fontcolor=white:fontsize=72:line_spacing=18:"
              f"x=(w-text_w)/2:y=(h-text_h)/2:box=0,fade=t=in:st=0:d=0.4,fade=t=out:st={per_scene-0.4}:d=0.4")
        cmd = [ffmpeg, "-y", "-f", "lavfi", "-i", f"color=c={PALETTE[i % len(PALETTE)]}:s=1080x1920:r=30:d={per_scene}",
               "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=stereo", "-t", str(per_scene), "-vf", vf,
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(clip)]
        r = subprocess.run(cmd, capture_output=True, timeout=180)
        if r.returncode != 0: raise RuntimeError("ffmpeg ব্যর্থ: " + r.stderr.decode()[-300:])
        clips.append(clip)
    lst = tmp / "list.txt"; lst.write_text("".join(f"file '{c}'\n" for c in clips))
    r = subprocess.run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out_path)],
                       capture_output=True, timeout=180)
    shutil.rmtree(tmp, ignore_errors=True)
    if r.returncode != 0: raise RuntimeError("ভিডিও জোড়া ব্যর্থ: " + r.stderr.decode()[-300:])
    return out_path


def agent_video_maker(ctx, p):
    scenes = p.get("scenes")
    if not scenes: raise ValueError("scenes দিন")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUTPUT_DIR / f"{uuid.uuid4().hex[:10]}.mp4"
    ctx.log(f"{len(scenes)}টি দৃশ্যের ভিডিও রেন্ডার হচ্ছে")
    render_video([str(s) for s in scenes], out)
    return {"video_file": out.name, "size": out.stat().st_size}


def youtube_access_token(ctx):
    cid, sec, rt = (ctx.secret("youtube_client_id"), ctx.secret("youtube_client_secret"),
                    ctx.secret("youtube_refresh_token"))
    if not (cid and sec and rt):
        raise RuntimeError("YouTube OAuth সংযোগ নেই (client id/secret/refresh token ভল্টে দিন)")
    data = urllib.parse.urlencode({"client_id": cid, "client_secret": sec,
                                   "refresh_token": rt, "grant_type": "refresh_token"}).encode()
    req = urllib.request.Request("https://oauth2.googleapis.com/token", data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r: return json.loads(r.read())["access_token"]
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"YouTube টোকেন রিফ্রেশ ব্যর্থ: {e.read().decode()[:200]}")


def agent_youtube_publisher(ctx, p):
    """Official YouTube Data API v3 resumable upload (OAuth)."""
    path = OUTPUT_DIR / os.path.basename(p.get("video_file", ""))
    if not path.is_file(): raise ValueError("ভিডিও ফাইল পাওয়া যায়নি")
    privacy = p.get("privacy", "private")
    if privacy not in ("private", "unlisted", "public"): raise ValueError("privacy ভুল")
    token = youtube_access_token(ctx)
    meta = {"snippet": {"title": str(p.get("title", "Untitled"))[:100],
                        "description": str(p.get("description", ""))[:4500],
                        "tags": [str(t)[:30] for t in (p.get("tags") or [])][:15],
                        "categoryId": str(p.get("category_id", "22"))},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    size = path.stat().st_size
    ctx.log(f"YouTube-এ আপলোড শুরু ({privacy})")
    init = urllib.request.Request(
        "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
        data=json.dumps(meta).encode(), method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8",
                 "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"})
    try:
        with urllib.request.urlopen(init, timeout=60) as r: upload_url = r.headers["Location"]
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"আপলোড শুরু ব্যর্থ: {e.read().decode()[:300]}")
    put = urllib.request.Request(upload_url, data=path.read_bytes(), method="PUT",
                                 headers={"Content-Type": "video/mp4", "Content-Length": str(size)})
    try:
        with urllib.request.urlopen(put, timeout=600) as r: res = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"আপলোড ব্যর্থ: {e.read().decode()[:300]}")
    vid = res.get("id")
    return {"video_id": vid, "url": f"https://youtu.be/{vid}", "privacy": privacy}


def agent_daily_channel(ctx, p):
    """Plan → render → publish. Chains the other agents."""
    plan = agent_content_planner(ctx, p)
    vid = agent_video_maker(ctx, {"scenes": plan["scenes"]})
    pub = agent_youtube_publisher(ctx, {**vid, "title": plan["title"], "description": plan.get("description", ""),
                                        "tags": plan.get("tags", []), "privacy": p.get("privacy", "private")})
    return {"title": plan["title"], **pub}


def agent_research(ctx, p):
    """Web-grounded research summary (Gemini + Google Search); optionally saved as a report."""
    topic = (p.get("topic") or "").strip()
    if not topic: raise ValueError("topic দিন")
    ctx.log("ওয়েব সার্চসহ গবেষণা চলছে")
    text = gemini(ctx, f"Research this topic using current web sources and write a concise structured summary "
                       f"with key facts and caveats. Reply in {p.get('language') or 'Bengali'}.\n{topic}", search=True)
    out = {"summary": text[:6000]}
    if p.get("save_report"):
        out["report"] = agent_report(ctx, {"topic": topic, "text": text})
    return out


PIPELINE_MAX_STEPS = 6


def agent_pipeline(ctx, p):
    """Run agents in order. Each step's result fills missing params of the next step."""
    steps = p.get("steps") or []
    if not (1 <= len(steps) <= PIPELINE_MAX_STEPS): raise ValueError(f"steps ১–{PIPELINE_MAX_STEPS}টি হতে হবে")
    prev, results = {}, []
    for i, st in enumerate(steps, 1):
        name = (st or {}).get("agent")
        if name not in AGENTS or name == "pipeline": raise ValueError(f"ধাপ {i}: অবৈধ এজেন্ট")
        params = {**prev, **((st or {}).get("params") or {})}
        ctx.log(f"ধাপ {i}/{len(steps)}: {name}")
        prev = AGENTS[name][0](ctx, params) or {}
        results.append({"agent": name, "result": prev})
    return {"steps": results}


RETRYABLE = {"content_planner": 3, "youtube_publisher": 3, "git_upload": 3, "report": 3,
             "blender": 2, "research": 3, "daily_channel": 2}

AGENTS = {
    "content_planner": (agent_content_planner, "ভাইরাল-ধাঁচের আইডিয়া, টাইটেল, স্ক্রিপ্ট (Gemini)"),
    "video_maker": (agent_video_maker, "স্ক্রিপ্ট থেকে ১০৮০×১৯২০ শর্ট ভিডিও (ffmpeg)"),
    "youtube_publisher": (agent_youtube_publisher, "YouTube-এ আপলোড (অফিসিয়াল OAuth API)"),
    "daily_channel": (agent_daily_channel, "প্ল্যান → ভিডিও → YouTube, পুরো পাইপলাইন"),
    "git_upload": (agent_git_upload, "GitHub-এ ফাইল আপলোড, ফোল্ডার নিজে বেছে নেয়"),
    "report": (agent_report, "রিপোর্ট লিখে reports/ ফোল্ডারে আপলোড"),
    "research": (agent_research, "ওয়েব-ভিত্তিক গবেষণা সারাংশ, চাইলে রিপোর্ট হিসেবে সেভ"),
    "pipeline": (agent_pipeline, "একাধিক এজেন্ট পরপর চালানো (সর্বোচ্চ ৬ ধাপ)"),
    "blender": (agent_blender, ".blend যাচাই, প্রিভিউ রেন্ডার ও আপলোড"),
}


# ───────────────────────── hub ─────────────────────────
class Hub:
    def __init__(self, store, app_secret):
        self.store = store; self.vault = Vault(store, app_secret)
        self._stop = threading.Event(); self._threads = []

    def submit(self, agent, params=None, source="manual"):
        if agent not in AGENTS: raise ValueError("অজানা এজেন্ট: " + agent)
        job = {"id": uuid.uuid4().hex[:12], "agent": agent, "params": params or {}, "status": "queued",
               "attempts": 0, "max_attempts": RETRYABLE.get(agent, 1), "not_before": None, "logs": [], "result": None, "error": None, "source": source, "created_at": utcnow()}
        self.store.add_job(job); return job["id"]

    def _run_one(self, job):
        ctx = Ctx(self, job["id"])
        try:
            res = AGENTS[job["agent"]][0](ctx, job.get("params") or {})
            self.store.update_job(job["id"], status="done", result=res, finished_at=utcnow())
        except Exception as e:
            traceback.print_exc()
            attempts = int(job.get("attempts", 0)) + 1
            if attempts < int(job.get("max_attempts", 1)) and not isinstance(e, ValueError):
                wait = RETRY_BASE_SEC * (2 ** (attempts - 1))  # ValueError = bad input, never retried
                ctx.log(f"ব্যর্থ ({str(e)[:120]}) — {wait}s পরে আবার চেষ্টা ({attempts}/{job.get('max_attempts')})")
                self.store.update_job(job["id"], status="queued", attempts=attempts,
                                      not_before=utcnow() + timedelta(seconds=wait))
            else:
                self.store.update_job(job["id"], status="failed", attempts=attempts,
                                      error=str(e)[:500], finished_at=utcnow())

    def _worker(self):
        while not self._stop.is_set():
            job = self.store.claim_job()
            if job: self._run_one(job)
            else: self._stop.wait(2)

    def add_schedule(self, agent, params, hhmm_utc):
        if agent not in AGENTS: raise ValueError("অজানা এজেন্ট")
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hhmm_utc or ""): raise ValueError("সময় HH:MM (UTC) হতে হবে")
        s = {"id": uuid.uuid4().hex[:10], "agent": agent, "params": params or {}, "time_utc": hhmm_utc,
             "last_run_date": "", "active": True}
        self.store.add_schedule(s); return s

    def tick_schedules(self, now=None):
        now = now or utcnow(); today = now.strftime("%Y-%m-%d"); hhmm = now.strftime("%H:%M"); n = 0
        for s in self.store.list_schedules():
            if s.get("active") and s["last_run_date"] != today and hhmm >= s["time_utc"]:
                self.store.update_schedule(s["id"], last_run_date=today)
                self.submit(s["agent"], s["params"], source="schedule:" + s["id"]); n += 1
        return n

    def _scheduler(self):
        while not self._stop.is_set():
            try: self.tick_schedules()
            except Exception: traceback.print_exc()
            self._stop.wait(30)

    def start(self):
        self.store.reset_running()  # jobs interrupted by a restart go back to the queue
        for _ in range(WORKERS):
            t = threading.Thread(target=self._worker, daemon=True); t.start(); self._threads.append(t)
        t = threading.Thread(target=self._scheduler, daemon=True); t.start(); self._threads.append(t)

    def stop(self): self._stop.set()


def public_job(j):
    def iso(v): return v.isoformat() if hasattr(v, "isoformat") else v
    return {"id": j["id"], "agent": j["agent"], "status": j["status"], "logs": j.get("logs", [])[-15:],
            "result": j.get("result"), "error": j.get("error"), "attempts": j.get("attempts", 0), "source": j.get("source"),
            "created_at": iso(j.get("created_at")), "finished_at": iso(j.get("finished_at"))}
