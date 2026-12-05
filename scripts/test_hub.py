"""Offline tests for hub core (no network/Mongo needed): python scripts/test_hub.py"""
import os, sys, time, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["HUB_DATA_DIR"] = tempfile.mkdtemp()
import hub as H

store = H.MemoryStore(); hub = H.Hub(store, "x" * 40)

# vault: encrypted at rest, rejects unknown names (e.g. passwords)
hub.vault.set("github_token", "ghp_secret")
assert "ghp_secret" not in store.vault_get("github_token") and hub.vault.get("github_token") == "ghp_secret"
for bad in ("instagram_password", "youtube_password"):
    try: hub.vault.set(bad, "pw"); raise SystemExit("password was accepted!")
    except ValueError: pass

# smart upload path
assert H.smart_path("scene v2.blend") == "blender/scene-v2.blend"
assert H.smart_path("../../etc/passwd.md") == "docs/passwd.md"

# upload + traversal guard
up = H.save_upload("a.blend", b"BLENDER-v300")
assert H.resolve_upload(up["file_id"]).is_file()
try: H.resolve_upload("../../etc/passwd"); raise SystemExit("traversal!")
except ValueError: pass

# blender validation rejects non-blend
bad = H.save_upload("x.blend", b"not a blend file")
H.AGENTS["blender"][0]  # exists
jid = hub.submit("blender", {"file_id": bad["file_id"]})

# job lifecycle in background workers
H.WORKERS = 1; hub.start()
for _ in range(50):
    j = store.get_job(jid)
    if j["status"] in ("done", "failed"): break
    time.sleep(0.2)
assert j["status"] == "failed" and "বৈধ .blend" in j["error"], j
assert store.pending_notifications()[0]["id"] == jid
store.ack(jid); assert not store.pending_notifications()

# scheduler runs once per day only
s = hub.add_schedule("report", {"text": "hi"}, "00:00")
assert hub.tick_schedules() == 1 and hub.tick_schedules() == 0
try: hub.add_schedule("report", {}, "25:99"); raise SystemExit("bad time")
except ValueError: pass

# video rendering (needs ffmpeg + a font)
import shutil
if shutil.which("ffmpeg") and any(os.path.exists(f) for f in H.FONT_CANDIDATES):
    out = H.OUTPUT_DIR; out.mkdir(parents=True, exist_ok=True)
    f = H.render_video(["Hello world", "Second scene text"], out / "t.mp4", per_scene=1)
    assert f.stat().st_size > 1000; print("video ok", f.stat().st_size)
else:
    print("skip video test (no ffmpeg/font)")

# ── upgrades: retry/backoff, no retry on bad input, cancel, pipeline ──
H.RETRY_BASE_SEC = 0
calls = {"n": 0}
def flaky(ctx, p):
    calls["n"] += 1
    if calls["n"] < 3: raise RuntimeError("temporary network error")
    return {"ok": calls["n"]}
H.AGENTS["flaky"] = (flaky, "t"); H.RETRYABLE["flaky"] = 3
jid2 = hub.submit("flaky")
for _ in range(60):
    j2 = store.get_job(jid2)
    if j2["status"] in ("done", "failed"): break
    time.sleep(0.2)
assert j2["status"] == "done" and j2["attempts"] == 2 and calls["n"] == 3, j2

def badinput(ctx, p): calls["bad"] = calls.get("bad", 0) + 1; raise ValueError("bad")
H.AGENTS["badinput"] = (badinput, "t"); H.RETRYABLE["badinput"] = 3
jid3 = hub.submit("badinput")
for _ in range(40):
    if store.get_job(jid3)["status"] == "failed": break
    time.sleep(0.2)
assert store.get_job(jid3)["status"] == "failed" and calls["bad"] == 1

hub.stop(); time.sleep(0.5)
store2 = H.MemoryStore(); hub2 = H.Hub(store2, "y" * 40)
cj = hub2.submit("report", {"text": "x"}); assert store2.cancel_job(cj) and not store2.cancel_job(cj)
assert store2.claim_job() is None  # cancelled jobs are never claimed

def add(ctx, p): return {"total": p.get("total", 0) + p["n"]}
H.AGENTS["add"] = (add, "t")
res = H.agent_pipeline(H.Ctx(hub2, cj), {"steps": [{"agent": "add", "params": {"n": 2}}, {"agent": "add", "params": {"n": 5}}]})
assert res["steps"][-1]["result"]["total"] == 7, res
for bad in ({"steps": []}, {"steps": [{"agent": "pipeline"}]}, {"steps": [{"agent": "nope"}]}):
    try: H.agent_pipeline(H.Ctx(hub2, cj), bad); raise SystemExit("pipeline accepted bad input")
    except ValueError: pass
print("ALL OK")
