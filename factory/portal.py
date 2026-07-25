"""FastAPI LAN portal for Podcast Shorts Factory."""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import shutil
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

import yaml
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db, jobs
from .config import ROOT, cfg

API = "/api/v1"
SESSION_COOKIE = "psf_session"
SESSION_HOURS = 12
ph = PasswordHasher()
_login_attempts: dict[str, list[float]] = {}


def _dict(row):
    return dict(row) if row else None


def _safe_clip(row):
    item = _dict(row)
    if item and item.get("hashtags"):
        try:
            item["hashtags"] = json.loads(item["hashtags"])
        except (TypeError, json.JSONDecodeError):
            item["hashtags"] = []
    return item


@asynccontextmanager
async def lifespan(_: FastAPI):
    jobs.start_worker()
    yield
    jobs.stop_worker()


app = FastAPI(title="Podcast Shorts Factory Portal", version="1.0.0",
              lifespan=lifespan)


class SetupBody(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=10, max_length=256)


class LoginBody(BaseModel):
    username: str
    password: str


class JobBody(BaseModel):
    kind: str
    url: str | None = None
    force: bool = False
    priority: int = Field(default=100, ge=1, le=999)


class SourceBody(BaseModel):
    url: str = Field(min_length=8, max_length=2048)


class PauseBody(BaseModel):
    paused: bool


class SettingsBody(BaseModel):
    provider: str | None = None
    model: str | None = None
    vision_model: str | None = None
    privacy: str | None = None
    post_times: list[str] | None = None
    platforms: list[str] | None = None
    auto_approve_top: int | None = Field(default=None, ge=1, le=20)
    cta_text: str | None = Field(default=None, max_length=120)
    trend_niche: str | None = Field(default=None, max_length=500)
    secrets: dict[str, str] | None = None


def _session(session_id: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
    if not session_id:
        raise HTTPException(401, "Anmeldung erforderlich")
    row = db.portal_session(session_id)
    if not row:
        raise HTTPException(401, "Sitzung abgelaufen")
    return row


def _mutation(session=Depends(_session), x_csrf_token: str | None = Header(default=None)):
    if not x_csrf_token or not secrets.compare_digest(x_csrf_token,
                                                       session["csrf_token"]):
        raise HTTPException(403, "Ungültiger CSRF-Schutz")
    return session


def _create_session(response: Response, user_id: int) -> str:
    sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    expires = (datetime.utcnow() + timedelta(hours=SESSION_HOURS)).isoformat()
    db.create_session(user_id, sid, csrf, expires)
    response.set_cookie(SESSION_COOKIE, sid, httponly=True, samesite="strict",
                        secure=False, max_age=SESSION_HOURS * 3600, path="/")
    return csrf


@app.get(f"{API}/auth/status")
def auth_status(session_id: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
    session = db.portal_session(session_id) if session_id else None
    return {"setup_required": db.portal_user_count() == 0,
            "authenticated": bool(session),
            "username": session["username"] if session else None,
            "csrf": session["csrf_token"] if session else None}


@app.post(f"{API}/auth/setup")
def setup(body: SetupBody, response: Response):
    if db.portal_user_count():
        raise HTTPException(409, "Ein Administratorkonto existiert bereits")
    user_id = db.create_portal_user(body.username, ph.hash(body.password))
    return {"ok": True, "csrf": _create_session(response, user_id)}


@app.post(f"{API}/auth/login")
def login(body: LoginBody, request: Request, response: Response):
    ip = request.client.host if request.client else "unknown"
    now = time.time()
    attempts = [x for x in _login_attempts.get(ip, []) if now - x < 600]
    if len(attempts) >= 8:
        raise HTTPException(429, "Zu viele Anmeldeversuche. Bitte später erneut versuchen.")
    user = db.portal_user(body.username)
    try:
        if not user:
            raise VerifyMismatchError
        ph.verify(user["password_hash"], body.password)
    except VerifyMismatchError:
        attempts.append(now)
        _login_attempts[ip] = attempts
        raise HTTPException(401, "Benutzername oder Passwort ist falsch")
    _login_attempts.pop(ip, None)
    return {"ok": True, "csrf": _create_session(response, user["id"])}


@app.post(f"{API}/auth/logout")
def logout(response: Response, session=Depends(_mutation)):
    db.delete_session(session["id"])
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@app.get(f"{API}/system")
def system(_: dict = Depends(_session)):
    usage = shutil.disk_usage(ROOT)
    running = next((dict(x) for x in db.jobs(20) if x["status"] == "running"), None)
    return {
        "publishing_paused": jobs.publishing_paused(),
        "running_job": running,
        "queue_count": len(db.clips_by_status("edited")),
        "candidate_count": len(db.clips_by_status("candidate")),
        "disk": {"free": usage.free, "total": usage.total},
        "checks": doctor_checks(),
    }


def doctor_checks():
    env_names = {
        "anthropic": "ANTHROPIC_API_KEY", "openrouter": "OPENROUTER_API_KEY",
        "groq": "GROQ_API_KEY", "nvidia": "NVIDIA_API_KEY",
        "gemini": "GEMINI_API_KEY", "openai": "OPENAI_API_KEY",
    }
    provider = cfg.get("llm.provider", "anthropic")
    key = env_names.get(provider)
    return [
        {"name": "Python", "ok": True, "detail": os.sys.version.split()[0]},
        {"name": "FFmpeg", "ok": bool(shutil.which("ffmpeg")),
         "detail": shutil.which("ffmpeg") or "nicht gefunden"},
        {"name": "Node/Remotion", "ok": bool(shutil.which("node")),
         "detail": shutil.which("node") or "optional, nicht gefunden"},
        {"name": f"KI-Zugang ({provider})",
         "ok": provider == "ollama" or bool(key and cfg.env(key)),
         "detail": "konfiguriert" if provider == "ollama" or bool(key and cfg.env(key))
         else "Schlüssel fehlt"},
        {"name": "YouTube OAuth", "ok": (ROOT / "youtube_token.json").exists(),
         "detail": "verbunden" if (ROOT / "youtube_token.json").exists()
         else "noch nicht verbunden"},
    ]


@app.post(f"{API}/system/publishing")
def pause(body: PauseBody, _: dict = Depends(_mutation)):
    jobs.set_publishing_paused(body.paused)
    return {"paused": body.paused}


@app.get(f"{API}/jobs")
def list_jobs(_: dict = Depends(_session)):
    return [_dict(x) for x in db.jobs()]


@app.post(f"{API}/jobs", status_code=201)
def create_job(body: JobBody, _: dict = Depends(_mutation)):
    allowed = {"find", "edit", "upload", "schedule", "stats", "scout",
               "compile", "trainer", "auto"}
    if body.kind not in allowed:
        raise HTTPException(422, "Unbekannter Auftragstyp")
    if body.kind in {"find", "auto"} and not body.url:
        raise HTTPException(422, "Für diesen Auftrag wird eine Video-URL benötigt")
    job_id = jobs.enqueue(body.kind, {"url": body.url, "force": body.force},
                          body.priority)
    return _dict(db.job(job_id))


@app.post(f"{API}/jobs/{{job_id}}/cancel")
def cancel_job(job_id: str, _: dict = Depends(_mutation)):
    row = db.job(job_id)
    if not row or row["status"] not in {"queued", "running"}:
        raise HTTPException(409, "Auftrag kann nicht abgebrochen werden")
    if row["status"] == "queued":
        db.update_job(job_id, status="cancelled", phase="Abgebrochen",
                      finished_at=datetime.utcnow().isoformat())
    else:
        db.update_job(job_id, cancel_requested=1)
    db.add_job_event(job_id, "Abbruch angefordert", "warning")
    return {"ok": True}


@app.post(f"{API}/jobs/{{job_id}}/retry", status_code=201)
def retry_job(job_id: str, _: dict = Depends(_mutation)):
    try:
        new_id = jobs.retry(job_id)
    except KeyError:
        raise HTTPException(404, "Auftrag nicht gefunden")
    return _dict(db.job(new_id))


@app.post(f"{API}/jobs/{{job_id}}/resume", status_code=201)
def resume_job(job_id: str, _: dict = Depends(_mutation)):
    try:
        new_id = jobs.resume(job_id)
    except (KeyError, ValueError) as ex:
        raise HTTPException(409, str(ex))
    return _dict(db.job(new_id))


@app.get(f"{API}/jobs/{{job_id}}/events")
def events_for_job(job_id: str, after: int = 0, _: dict = Depends(_session)):
    return [_dict(x) for x in db.job_events(job_id, after)]


@app.get(f"{API}/events")
async def events(_: dict = Depends(_session)):
    async def stream():
        snapshot = ""
        while True:
            data = json.dumps([dict(x) for x in db.jobs(30)], default=str)
            if data != snapshot:
                snapshot = data
                yield f"event: jobs\ndata: {data}\n\n"
            yield ": keepalive\n\n"
            await asyncio.sleep(2)
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})


@app.get(f"{API}/sources")
def sources(_: dict = Depends(_session)):
    configured = cfg.get("scheduler.sources", []) or []
    known = [_dict(x) for x in db.sources_all()]
    return {"configured": configured, "processed": known}


@app.post(f"{API}/sources")
def add_source(body: SourceBody, _: dict = Depends(_mutation)):
    data = _read_config()
    values = data.setdefault("scheduler", {}).setdefault("sources", [])
    if body.url not in values:
        values.append(body.url)
        _write_config(data)
    return {"configured": values}


@app.delete(f"{API}/sources/{{index}}")
def delete_source(index: int, _: dict = Depends(_mutation)):
    data = _read_config()
    values = data.setdefault("scheduler", {}).setdefault("sources", [])
    if index < 0 or index >= len(values):
        raise HTTPException(404, "Quelle nicht gefunden")
    values.pop(index)
    _write_config(data)
    return {"configured": values}


@app.get(f"{API}/clips")
def clips(status: str | None = None, _: dict = Depends(_session)):
    rows = db.clips_by_status(status) if status else db.clips_all()
    return [_safe_clip(x) for x in rows]


@app.post(f"{API}/clips/{{clip_id}}/status")
def clip_status(clip_id: int, body: dict, _: dict = Depends(_mutation)):
    status = body.get("status")
    if status not in {"candidate", "approved", "rejected", "edited", "uploaded"}:
        raise HTTPException(422, "Ungültiger Clipstatus")
    if not db.clip_by_id(clip_id):
        raise HTTPException(404, "Clip nicht gefunden")
    db.set_clip_status(clip_id, status)
    return _safe_clip(db.clip_by_id(clip_id))


@app.post(f"{API}/clips/{{clip_id}}/render", status_code=201)
def render_clip(clip_id: int, _: dict = Depends(_mutation)):
    clip = db.clip_by_id(clip_id)
    if not clip:
        raise HTTPException(404, "Clip nicht gefunden")
    db.set_clip_status(clip_id, "approved")
    return _dict(db.job(jobs.enqueue("edit", {"clip_id": clip_id}, 50)))


@app.get(f"{API}/clips/{{clip_id}}/media")
def clip_media(clip_id: int, _: dict = Depends(_session)):
    clip = db.clip_by_id(clip_id)
    if not clip or not clip["rendered_path"]:
        raise HTTPException(404, "Keine Vorschau vorhanden")
    path = Path(clip["rendered_path"]).resolve()
    allowed = [ROOT.resolve(), (ROOT / "workdir").resolve(), (ROOT / "output").resolve()]
    if not path.exists() or not any(path == base or base in path.parents for base in allowed):
        raise HTTPException(404, "Mediendatei nicht gefunden")
    return FileResponse(path, media_type="video/mp4", filename=path.name)


@app.get(f"{API}/analytics")
def analytics(_: dict = Depends(_session)):
    summary = _dict(db.metrics_summary())
    uploads = []
    with db.conn() as c:
        uploads = [dict(x) for x in c.execute(
            """SELECT u.*,c.title,COALESCE(MAX(m.views),0) views,
               COALESCE(MAX(m.likes),0) likes,COALESCE(MAX(m.comments),0) comments,
               COALESCE(MAX(m.avg_watch_pct),0) avg_watch_pct
               FROM uploads u JOIN clips c ON c.id=u.clip_id
               LEFT JOIN metrics m ON m.upload_id=u.id
               GROUP BY u.id ORDER BY u.created_at DESC LIMIT 100""").fetchall()]
    learnings = (ROOT / cfg.get("manager.learnings_file", "learnings.md"))
    return {"summary": summary, "uploads": uploads,
            "learnings": learnings.read_text(encoding="utf-8") if learnings.exists() else ""}


def _read_config():
    return yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")) or {}


def _write_config(data):
    path = ROOT / "config.yaml"
    backup = ROOT / "config.yaml.bak"
    temp = ROOT / "config.yaml.tmp"
    shutil.copy2(path, backup)
    temp.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
                    encoding="utf-8")
    temp.replace(path)
    cfg._d = data


def _secret_status():
    names = ["ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY",
             "NVIDIA_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY",
             "PEXELS_API_KEY"]
    out = {}
    for name in names:
        value = cfg.env(name, "") or ""
        out[name] = {"configured": bool(value and not value.endswith("...")),
                     "ending": value[-4:] if len(value) >= 4 and value else ""}
    return out


@app.get(f"{API}/settings")
def settings(_: dict = Depends(_session)):
    return {
        "provider": cfg.get("llm.provider"), "model": cfg.get("llm.model"),
        "vision_model": cfg.get("llm.vision_model"),
        "privacy": cfg.get("uploader.privacy"),
        "post_times": cfg.get("uploader.post_times", []),
        "platforms": cfg.get("uploader.platforms", []),
        "auto_approve_top": cfg.get("finder.auto_approve_top"),
        "cta_text": cfg.get("editor.cta_text"),
        "trend_niche": cfg.get("trend_scout.niche"),
        "secrets": _secret_status(),
    }


def _update_env(values: dict[str, str]):
    allowed = set(_secret_status())
    path = ROOT / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    existing = {}
    for i, line in enumerate(lines):
        if "=" in line and not line.lstrip().startswith("#"):
            existing[line.split("=", 1)[0].strip()] = i
    for key, value in values.items():
        if key not in allowed or not value:
            continue
        line = f"{key}={value}"
        if key in existing:
            lines[existing[key]] = line
        else:
            lines.append(line)
        os.environ[key] = value
    temp = ROOT / ".env.tmp"
    temp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temp.replace(path)


@app.put(f"{API}/settings")
def save_settings(body: SettingsBody, _: dict = Depends(_mutation)):
    data = _read_config()
    if body.provider is not None:
        if body.provider not in {"anthropic", "openrouter", "groq", "nvidia",
                                 "gemini", "ollama", "openai"}:
            raise HTTPException(422, "Unbekannter KI-Provider")
        data.setdefault("llm", {})["provider"] = body.provider
    for key in ("model", "vision_model"):
        value = getattr(body, key)
        if value is not None:
            data.setdefault("llm", {})[key] = value
    if body.privacy is not None:
        if body.privacy not in {"private", "unlisted", "public"}:
            raise HTTPException(422, "Ungültige Sichtbarkeit")
        data.setdefault("uploader", {})["privacy"] = body.privacy
    if body.post_times is not None:
        for value in body.post_times:
            try:
                datetime.strptime(value, "%H:%M")
            except ValueError:
                raise HTTPException(422, f"Ungültige Uhrzeit: {value}")
        data.setdefault("uploader", {})["post_times"] = body.post_times
    if body.platforms is not None:
        data.setdefault("uploader", {})["platforms"] = body.platforms
    if body.auto_approve_top is not None:
        data.setdefault("finder", {})["auto_approve_top"] = body.auto_approve_top
    if body.cta_text is not None:
        data.setdefault("editor", {})["cta_text"] = body.cta_text
    if body.trend_niche is not None:
        data.setdefault("trend_scout", {})["niche"] = body.trend_niche
    _write_config(data)
    if body.secrets:
        _update_env(body.secrets)
    return settings(_)


DIST = ROOT / "factory" / "portal_static"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="portal-assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        candidate = (DIST / path).resolve()
        if path and candidate.exists() and DIST.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(DIST / "index.html")
else:
    @app.get("/", include_in_schema=False)
    def missing_ui():
        return JSONResponse({"message": "Portal-Oberfläche fehlt. Bitte portal/build ausführen."},
                            status_code=503)
