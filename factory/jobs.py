"""Persistent single-worker job queue shared by the LAN portal and CLI."""
from __future__ import annotations

import json
import threading
import time
import traceback
from datetime import datetime

from . import db

_worker: threading.Thread | None = None
_stop = threading.Event()


class JobCancelled(RuntimeError):
    pass


def publishing_paused() -> bool:
    return db.get_state("publishing_paused", "0") == "1"


def set_publishing_paused(paused: bool) -> None:
    db.set_state("publishing_paused", "1" if paused else "0")


def _checkpoint(job_id: str, phase: str, progress: int) -> None:
    row = db.job(job_id)
    if row and row["cancel_requested"]:
        raise JobCancelled("Auftrag wurde abgebrochen")
    db.update_job(job_id, phase=phase, progress=progress)
    db.add_job_event(job_id, phase)


def _run_job(row) -> None:
    from .agents import (compiler, editor, finder, finishing_editor, manager,
                         trainer, trend_scout, uploader)
    payload = json.loads(row["payload_json"] or "{}")
    kind, job_id = row["kind"], row["id"]

    if kind == "find":
        _checkpoint(job_id, "Podcast wird analysiert", 10)
        finder.find(payload["url"])
        _checkpoint(job_id, "Kandidaten gespeichert", 100)
    elif kind == "edit":
        _checkpoint(job_id, "Freigegebene Clips werden gerendert", 15)
        editor.edit_all()
        _checkpoint(job_id, "Technische Qualitätsprüfung", 75)
        finishing_editor.finish_all()
        _checkpoint(job_id, "Renderings fertig", 100)
    elif kind == "upload":
        if publishing_paused():
            raise RuntimeError("Veröffentlichungen sind global pausiert")
        _checkpoint(job_id, "Uploads werden vorbereitet", 15)
        uploader.upload_all(assume_yes=True)
        _checkpoint(job_id, "Uploads abgeschlossen", 100)
    elif kind == "schedule":
        if publishing_paused():
            raise RuntimeError("Veröffentlichungen sind global pausiert")
        _checkpoint(job_id, "Veröffentlichungen werden eingeplant", 20)
        uploader.schedule_day()
        _checkpoint(job_id, "Kalender aktualisiert", 100)
    elif kind == "stats":
        _checkpoint(job_id, "Kennzahlen werden abgerufen", 20)
        manager.collect()
        manager.report()
        _checkpoint(job_id, "Analyse aktualisiert", 100)
    elif kind == "scout":
        _checkpoint(job_id, "Trends werden recherchiert", 20)
        trend_scout.scout()
        _checkpoint(job_id, "Trends aktualisiert", 100)
    elif kind == "compile":
        _checkpoint(job_id, "Wochenepisode wird erstellt", 10)
        compiler.compile_episode(upload=False, force=bool(payload.get("force")))
        _checkpoint(job_id, "Wochenepisode fertig", 100)
    elif kind == "trainer":
        _checkpoint(job_id, "Playbooks werden ausgewertet", 20)
        trainer.train()
        _checkpoint(job_id, "Training abgeschlossen", 100)
    elif kind == "auto":
        from run import auto_approve_top
        from .config import cfg
        _checkpoint(job_id, "Podcast wird analysiert", 5)
        finder.find(payload["url"])
        _checkpoint(job_id, "Beste Clips werden freigegeben", 30)
        auto_approve_top(cfg.get("finder.auto_approve_top", 3))
        _checkpoint(job_id, "Clips werden gerendert", 40)
        editor.edit_all()
        _checkpoint(job_id, "Qualität wird geprüft", 72)
        finishing_editor.finish_all()
        finishing_editor.ensure_floor()
        _checkpoint(job_id, "Veröffentlichung wird vorbereitet", 86)
        if publishing_paused():
            db.add_job_event(job_id, "Veröffentlichung pausiert – Clips bleiben in der Queue",
                             "warning")
        else:
            uploader.upload_all(assume_yes=True)
        _checkpoint(job_id, "Kennzahlen werden aktualisiert", 95)
        manager.collect()
        manager.report()
        _checkpoint(job_id, "Produktion abgeschlossen", 100)
    else:
        raise ValueError(f"Unbekannter Auftragstyp: {kind}")


def _loop() -> None:
    while not _stop.is_set():
        row = db.next_job()
        if not row:
            _stop.wait(0.75)
            continue
        job_id = row["id"]
        db.update_job(job_id, status="running", started_at=datetime.utcnow().isoformat(),
                      phase="Startet", progress=1, error=None)
        db.add_job_event(job_id, "Auftrag gestartet")
        try:
            _run_job(db.job(job_id))
        except JobCancelled as ex:
            db.update_job(job_id, status="cancelled", phase="Abgebrochen",
                          error=str(ex), finished_at=datetime.utcnow().isoformat())
            db.add_job_event(job_id, str(ex), "warning")
        except Exception as ex:  # noqa: BLE001
            db.update_job(job_id, status="failed", phase="Fehlgeschlagen",
                          error=str(ex), finished_at=datetime.utcnow().isoformat())
            db.add_job_event(job_id, f"{ex}\n{traceback.format_exc(limit=4)}", "error")
        else:
            db.update_job(job_id, status="completed", phase="Abgeschlossen",
                          progress=100, finished_at=datetime.utcnow().isoformat())
            db.add_job_event(job_id, "Auftrag erfolgreich abgeschlossen")


def start_worker() -> None:
    global _worker
    if _worker and _worker.is_alive():
        return
    db.recover_interrupted_jobs()
    _stop.clear()
    _worker = threading.Thread(target=_loop, name="factory-job-worker", daemon=True)
    _worker.start()


def stop_worker() -> None:
    _stop.set()
    if _worker:
        _worker.join(timeout=3)


def enqueue(kind: str, payload: dict | None = None, priority: int = 100) -> str:
    return db.create_job(kind, payload, priority)


def retry(job_id: str) -> str:
    old = db.job(job_id)
    if not old:
        raise KeyError(job_id)
    return enqueue(old["kind"], json.loads(old["payload_json"] or "{}"),
                   old["priority"])


def resume(job_id: str) -> str:
    old = db.job(job_id)
    if not old or old["status"] not in {"interrupted", "failed", "cancelled"}:
        raise ValueError("Nur unterbrochene oder fehlgeschlagene Aufträge können fortgesetzt werden")
    return retry(job_id)

