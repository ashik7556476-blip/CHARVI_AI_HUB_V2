#!/usr/bin/env python3
"""CHARVI remote live verification.

Usage:
  python scripts/live_verify.py https://YOUR-APP.onrender.com ADMIN_USERNAME
  (the script securely prompts for the password; alternatively set CHARVI_ADMIN_PASSWORD)

Optional local diagnostics (never printed):
  MONGODB_URI=... MONGODB_DB_NAME=charvi_master_admin
  GEMINI_API_KEY=... GEMINI_MODEL=gemini-2.5-flash

The remote test checks Render /health (real MongoDB ping), admin login,
activation flow, device authentication, and an actual Gemini chat request.
The optional local checks test MongoDB and Gemini directly from this machine.
"""
import json
import os
import sys
import uuid
import getpass
import urllib.request
import urllib.error

TIMEOUT = 60


def request(base, method, path, body=None, token=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
            raw = response.read().decode("utf-8", errors="replace")
            try:
                return response.status, json.loads(raw or "{}")
            except json.JSONDecodeError:
                return response.status, {"raw": raw[:300]}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw or "{}")
        except json.JSONDecodeError:
            return exc.code, {"error": raw[:300]}
    except Exception as exc:
        return 0, {"error": type(exc).__name__ + ": " + str(exc)[:180]}


def report(name, passed, detail=""):
    print(("PASS  " if passed else "FAIL  ") + name + (" — " + detail if detail else ""))
    return bool(passed)


def optional_local_mongo():
    uri = os.getenv("MONGODB_URI", "").strip()
    if not uri:
        print("SKIP  Local MongoDB direct test (MONGODB_URI not set on this machine)")
        return None
    try:
        from pymongo import MongoClient
        client = MongoClient(uri, serverSelectionTimeoutMS=12000, connectTimeoutMS=12000)
        client.admin.command("ping")
        client.close()
        return report("Local MongoDB direct ping", True)
    except Exception as exc:
        return report("Local MongoDB direct ping", False, type(exc).__name__)


def optional_local_gemini():
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        print("SKIP  Local Gemini direct test (GEMINI_API_KEY not set on this machine)")
        return None
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {"contents": [{"role": "user", "parts": [{"text": "Reply with exactly CHARVI_GEMINI_DIRECT_OK"}]}],
               "generationConfig": {"temperature": 0, "maxOutputTokens": 30}}
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
        headers={"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            data = json.loads(response.read().decode())
        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
        return report("Local Gemini direct generateContent", bool(text), "response received; content hidden" if text else "empty response")
    except urllib.error.HTTPError as exc:
        # Do not print the response body; it can contain provider diagnostics.
        return report("Local Gemini direct generateContent", False, f"HTTP {exc.code}; check key, model and quota")
    except Exception as exc:
        return report("Local Gemini direct generateContent", False, type(exc).__name__)


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        raise SystemExit(2)
    base, username = sys.argv[1].rstrip("/"), sys.argv[2]
    password = os.getenv("CHARVI_ADMIN_PASSWORD", "") or getpass.getpass("Render Admin Password: ")
    if not password:
        print("Admin password was not provided.")
        raise SystemExit(2)
    results = []
    print("CHARVI LIVE VERIFICATION")
    print("Target:", base)

    # /health runs client.admin.command('ping'), so this is a real server-side DB test.
    status, health = request(base, "GET", "/health")
    results.append(report("Render MongoDB live ping", status == 200 and health.get("mongodb") == "connected",
                          "database ping confirmed" if status == 200 and health.get("mongodb") == "connected" else f"HTTP {status}"))
    results.append(report("Gemini key present on Render", status == 200 and health.get("gemini_configured") is True))

    # Authenticate without creating any persistent test state first.
    status, login = request(base, "POST", "/api/admin/login", {"username": username, "password": password})
    if status != 200 or not login.get("access_token"):
        results.append(report("Admin login", False, f"HTTP {status}; remaining remote checks stopped"))
        local = [optional_local_mongo(), optional_local_gemini()]
        results.extend(x for x in local if x is not None)
        print("\nRESULT:", "ALL PASSED" if all(results) else "CHECKS FAILED")
        raise SystemExit(0 if all(results) else 1)
    results.append(report("Admin login", True))
    admin = login["access_token"]

    code_id = None
    device_hash = None
    try:
        status, created = request(base, "POST", "/api/admin/codes",
                                  {"count": 1, "label": "temporary-live-verify"}, admin)
        code_rows = created.get("codes", []) if isinstance(created, dict) else []
        if status != 200 or not code_rows:
            results.append(report("Temporary activation code", False, f"HTTP {status}"))
            raise RuntimeError("Could not create a temporary activation code")
        code = code_rows[0]["code"]
        code_id = code_rows[0].get("id")
        results.append(report("Temporary activation code", True))

        device_id = "charvi-live-check-" + uuid.uuid4().hex
        device_name = "temporary-live-verify-" + uuid.uuid4().hex[:8]
        status, activated = request(base, "POST", "/api/activate",
            {"device_id": device_id, "code": code, "device_name": device_name})
        token = activated.get("access_token") if isinstance(activated, dict) else None
        if status != 200 or not token:
            results.append(report("Temporary device activation", False, f"HTTP {status}"))
            raise RuntimeError("Temporary device activation failed")
        results.append(report("Temporary device activation", True))

        status, device_status = request(base, "GET", "/api/system/status", token=token)
        results.append(report("Device token authentication", status == 200 and device_status.get("ok") is True,
                              f"HTTP {status}"))

        status, chat = request(base, "POST", "/api/ai/chat",
                               {"message": "Reply with exactly CHARVI_GEMINI_LIVE_OK"}, token)
        gemini_ok = status == 200 and bool(chat.get("reply")) and not chat.get("degraded_mode") and not chat.get("empty_response")
        results.append(report("Render Gemini live generateContent", gemini_ok,
                              "real response received; content hidden" if gemini_ok else f"HTTP {status}; check key/model/quota"))
    finally:
        # Remove temporary device and revoke its one-use code, even if a check fails.
        status, listing = request(base, "GET", "/api/admin/devices", token=admin)
        items = listing.get("items", []) if isinstance(listing, dict) else []
        temporary = [x for x in items if str(x.get("device_name", "")).startswith("temporary-live-verify-")]
        cleanup_ok = status == 200
        for item in temporary:
            cs, _ = request(base, "PATCH", "/api/admin/devices/" + item["device_hash"], {"action": "remove"}, admin)
            cleanup_ok = cleanup_ok and cs == 200
        if code_id:
            cs, _ = request(base, "PATCH", "/api/admin/codes/" + code_id, {"action": "revoke"}, admin)
            cleanup_ok = cleanup_ok and cs == 200
        results.append(report("Temporary test data cleanup", cleanup_ok))

    local = [optional_local_mongo(), optional_local_gemini()]
    results.extend(x for x in local if x is not None)
    print("\nRESULT:", "ALL PASSED" if all(results) else "CHECKS FAILED")
    raise SystemExit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
