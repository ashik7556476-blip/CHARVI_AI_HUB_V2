"""FastAPI routes for the Agent Hub. Owner (Master Admin) only."""
from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel, Field
from pathlib import Path
import hub as H


def build_router(hub_obj, admin_identity, owner_required, audit):
    r = APIRouter()

    def owner(authorization):
        a = admin_identity(authorization); owner_required(a); return a

    class JobBody(BaseModel):
        agent: str
        params: dict = Field(default_factory=dict)

    class ScheduleBody(BaseModel):
        agent: str
        params: dict = Field(default_factory=dict)
        time_utc: str

    class SecretBody(BaseModel):
        name: str
        value: str

    @r.get("/hub", response_class=HTMLResponse)
    def page():
        return (Path(__file__).parent / "templates" / "hub.html").read_text(encoding="utf-8")

    @r.get("/api/hub/agents")
    def agents(authorization: str = Header(default="")):
        owner(authorization)
        return {"agents": [{"name": k, "about": v[1]} for k, v in H.AGENTS.items()]}

    @r.post("/api/hub/jobs")
    def submit(body: JobBody, authorization: str = Header(default="")):
        a = owner(authorization)
        try: jid = hub_obj.submit(body.agent, body.params)
        except ValueError as e: raise HTTPException(400, str(e))
        audit(a["id"], "hub_job", f"{body.agent}:{jid}")
        return {"ok": True, "job_id": jid}

    @r.get("/api/hub/jobs")
    def jobs(authorization: str = Header(default="")):
        owner(authorization)
        return {"jobs": [H.public_job(j) for j in hub_obj.store.list_jobs()]}

    @r.get("/api/hub/jobs/{jid}")
    def job(jid: str, authorization: str = Header(default="")):
        owner(authorization)
        j = hub_obj.store.get_job(jid)
        if not j: raise HTTPException(404, "কাজ পাওয়া যায়নি")
        return H.public_job(j)

    @r.post("/api/hub/jobs/{jid}/cancel")
    def cancel(jid: str, authorization: str = Header(default="")):
        a = owner(authorization)
        if not hub_obj.store.cancel_job(jid): raise HTTPException(409, "শুধু অপেক্ষমাণ কাজ বাতিল করা যায়")
        audit(a["id"], "hub_job_cancel", jid); return {"ok": True}

    @r.get("/api/hub/notifications")
    def notifications(authorization: str = Header(default="")):
        owner(authorization)
        return {"finished": [H.public_job(j) for j in hub_obj.store.pending_notifications()]}

    @r.post("/api/hub/notifications/{jid}/ack")
    def ack(jid: str, authorization: str = Header(default="")):
        owner(authorization); hub_obj.store.ack(jid); return {"ok": True}

    @r.post("/api/hub/upload")
    async def upload(request: Request, authorization: str = Header(default=""), x_filename: str = Header(default="file")):
        owner(authorization)
        raw = await request.body()
        try: return {"ok": True, **H.save_upload(x_filename, raw)}
        except ValueError as e: raise HTTPException(400, str(e))

    @r.get("/api/hub/outputs/{name}")
    def output(name: str, authorization: str = Header(default="")):
        owner(authorization)
        p = H.OUTPUT_DIR / Path(name).name
        if not p.is_file(): raise HTTPException(404, "ফাইল নেই")
        return FileResponse(str(p))

    @r.get("/api/hub/schedules")
    def schedules(authorization: str = Header(default="")):
        owner(authorization); return {"schedules": hub_obj.store.list_schedules()}

    @r.post("/api/hub/schedules")
    def add_schedule(body: ScheduleBody, authorization: str = Header(default="")):
        a = owner(authorization)
        try: s = hub_obj.add_schedule(body.agent, body.params, body.time_utc)
        except ValueError as e: raise HTTPException(400, str(e))
        audit(a["id"], "hub_schedule_add", s["id"]); return {"ok": True, "schedule": s}

    @r.delete("/api/hub/schedules/{sid}")
    def del_schedule(sid: str, authorization: str = Header(default="")):
        a = owner(authorization)
        if not hub_obj.store.delete_schedule(sid): raise HTTPException(404, "পাওয়া যায়নি")
        audit(a["id"], "hub_schedule_del", sid); return {"ok": True}

    @r.get("/api/hub/vault")
    def vault_names(authorization: str = Header(default="")):
        owner(authorization)
        return {"stored": hub_obj.vault.names(), "allowed": sorted(H.ALLOWED_SECRETS)}

    @r.post("/api/hub/vault")
    def vault_set(body: SecretBody, authorization: str = Header(default="")):
        a = owner(authorization)
        try: hub_obj.vault.set(body.name, body.value.strip())
        except ValueError as e: raise HTTPException(400, str(e))
        audit(a["id"], "hub_vault_set", body.name); return {"ok": True}

    @r.delete("/api/hub/vault/{name}")
    def vault_del(name: str, authorization: str = Header(default="")):
        a = owner(authorization)
        if not hub_obj.vault.delete(name): raise HTTPException(404, "পাওয়া যায়নি")
        audit(a["id"], "hub_vault_del", name); return {"ok": True}

    return r
