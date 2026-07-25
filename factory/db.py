"""Tiny SQLite store shared by all four agents."""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime

from .config import ROOT

DB_PATH = ROOT / "factory.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY,
    url TEXT UNIQUE,
    title TEXT,
    video_path TEXT,
    transcript_json TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS clips (
    id INTEGER PRIMARY KEY,
    source_id INTEGER,
    start REAL,
    end REAL,
    title TEXT,
    reason TEXT,
    score REAL,
    caption TEXT,
    hashtags TEXT,
    status TEXT DEFAULT 'candidate',   -- candidate | approved | rejected | edited | uploaded
    rendered_path TEXT,
    created_at TEXT,
    FOREIGN KEY(source_id) REFERENCES sources(id)
);
CREATE TABLE IF NOT EXISTS uploads (
    id INTEGER PRIMARY KEY,
    clip_id INTEGER,
    platform TEXT,
    external_id TEXT,
    url TEXT,
    created_at TEXT,
    FOREIGN KEY(clip_id) REFERENCES clips(id)
);
CREATE TABLE IF NOT EXISTS metrics (
    id INTEGER PRIMARY KEY,
    upload_id INTEGER,
    views INTEGER,
    likes INTEGER,
    comments INTEGER,
    shares INTEGER,
    avg_watch_pct REAL,
    measured_at TEXT,
    FOREIGN KEY(upload_id) REFERENCES uploads(id)
);
CREATE TABLE IF NOT EXISTS schema_versions (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS portal_users (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS portal_sessions (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    csrf_token TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES portal_users(id)
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    trigger TEXT NOT NULL DEFAULT 'portal',
    status TEXT NOT NULL DEFAULT 'queued',
    priority INTEGER NOT NULL DEFAULT 100,
    progress INTEGER NOT NULL DEFAULT 0,
    phase TEXT NOT NULL DEFAULT 'Wartet',
    error TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS job_events (
    id INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(job_id) REFERENCES jobs(id)
);
CREATE TABLE IF NOT EXISTS portal_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS qa_results (
    id INTEGER PRIMARY KEY,
    clip_id INTEGER NOT NULL,
    passed INTEGER NOT NULL,
    findings_json TEXT NOT NULL DEFAULT '[]',
    measured_at TEXT NOT NULL,
    FOREIGN KEY(clip_id) REFERENCES clips(id)
);
"""


@contextmanager
def conn():
    """`with conn() as c:` — commits on success AND closes the connection.
    (A bare sqlite3 connection's `with` only commits; it never closes, which
    leaks a file handle per call.)"""
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    for mig in ("ALTER TABLE sources ADD COLUMN channel TEXT",
                "ALTER TABLE clips ADD COLUMN review_notes TEXT",
                "ALTER TABLE clips ADD COLUMN review_attempts INTEGER DEFAULT 0",
                # format experiments: NULL = regular clip, 'montage' = the
                # multi-moment montage Short — lets the Manager compare formats
                "ALTER TABLE clips ADD COLUMN kind TEXT"):
        try:                                # migrate older databases
            c.execute(mig)
        except sqlite3.OperationalError:    # column already exists
            pass
    try:
        with c:
            yield c
    finally:
        c.close()


def now() -> str:
    return datetime.utcnow().isoformat()


# ── source helpers ────────────────────────────────────────────────
def upsert_source(url, title, video_path, transcript, channel="") -> int:
    with conn() as c:
        c.execute(
            """INSERT INTO sources(url,title,video_path,transcript_json,channel,created_at)
               VALUES(?,?,?,?,?,?)
               ON CONFLICT(url) DO UPDATE SET
                 title=excluded.title, video_path=excluded.video_path,
                 transcript_json=excluded.transcript_json, channel=excluded.channel""",
            (url, title, str(video_path), json.dumps(transcript), channel, now()),
        )
        return c.execute("SELECT id FROM sources WHERE url=?", (url,)).fetchone()[0]


def add_clip(source_id, start, end, title, reason, score, caption, hashtags) -> int:
    with conn() as c:
        cur = c.execute(
            """INSERT INTO clips(source_id,start,end,title,reason,score,caption,hashtags,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (source_id, start, end, title, reason, score, caption,
             json.dumps(hashtags), now()),
        )
        return cur.lastrowid


def clips_by_status(status: str):
    with conn() as c:
        return c.execute("SELECT * FROM clips WHERE status=? ORDER BY score DESC",
                         (status,)).fetchall()


def set_clip_status(clip_id, status, rendered_path=None):
    with conn() as c:
        if rendered_path:
            c.execute("UPDATE clips SET status=?, rendered_path=? WHERE id=?",
                      (status, str(rendered_path), clip_id))
        else:
            c.execute("UPDATE clips SET status=? WHERE id=?", (status, clip_id))


def get_source(source_id):
    with conn() as c:
        return c.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()


def clip_by_id(clip_id):
    with conn() as c:
        return c.execute("SELECT * FROM clips WHERE id=?", (clip_id,)).fetchone()


def uploaded_to(clip_id, platform: str) -> bool:
    with conn() as c:
        return c.execute("SELECT 1 FROM uploads WHERE clip_id=? AND platform=?",
                         (clip_id, platform)).fetchone() is not None


def set_review(clip_id, notes: str) -> None:
    """Store the Manager's bounce notes and count the attempt."""
    with conn() as c:
        c.execute("""UPDATE clips SET review_notes=?,
                     review_attempts=COALESCE(review_attempts,0)+1 WHERE id=?""",
                  (notes, clip_id))


def processed_urls() -> set:
    """All source video URLs already processed (to skip them next run)."""
    with conn() as c:
        return {r[0] for r in c.execute("SELECT url FROM sources").fetchall()}


def record_upload(clip_id, platform, external_id, url) -> int:
    with conn() as c:
        cur = c.execute(
            """INSERT INTO uploads(clip_id,platform,external_id,url,created_at)
               VALUES(?,?,?,?,?)""",
            (clip_id, platform, external_id, url, now()),
        )
        return cur.lastrowid


# ── portal helpers ───────────────────────────────────────────────
def portal_user_count() -> int:
    with conn() as c:
        return c.execute("SELECT COUNT(*) FROM portal_users").fetchone()[0]


def create_portal_user(username: str, password_hash: str) -> int:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO portal_users(username,password_hash,created_at) VALUES(?,?,?)",
            (username, password_hash, now()))
        return int(cur.lastrowid)


def portal_user(username: str):
    with conn() as c:
        return c.execute("SELECT * FROM portal_users WHERE username=?",
                         (username,)).fetchone()


def create_session(user_id: int, session_id: str, csrf: str, expires_at: str) -> None:
    with conn() as c:
        c.execute("""INSERT INTO portal_sessions
                     (id,user_id,csrf_token,expires_at,created_at) VALUES(?,?,?,?,?)""",
                  (session_id, user_id, csrf, expires_at, now()))


def portal_session(session_id: str):
    with conn() as c:
        return c.execute(
            """SELECT s.*,u.username FROM portal_sessions s
               JOIN portal_users u ON u.id=s.user_id
               WHERE s.id=? AND s.expires_at>?""", (session_id, now())).fetchone()


def delete_session(session_id: str) -> None:
    with conn() as c:
        c.execute("DELETE FROM portal_sessions WHERE id=?", (session_id,))


def create_job(kind: str, payload: dict | None = None, priority: int = 100,
               trigger: str = "portal") -> str:
    job_id = str(uuid.uuid4())
    with conn() as c:
        c.execute("""INSERT INTO jobs
                     (id,kind,payload_json,trigger,status,priority,created_at)
                     VALUES(?,?,?,?,?,?,?)""",
                  (job_id, kind, json.dumps(payload or {}), trigger, "queued",
                   priority, now()))
        c.execute("""INSERT INTO job_events(job_id,message,created_at)
                     VALUES(?,?,?)""", (job_id, "Auftrag eingereiht", now()))
    return job_id


def jobs(limit: int = 100):
    with conn() as c:
        return c.execute("""SELECT * FROM jobs ORDER BY
                            CASE status WHEN 'running' THEN 0 WHEN 'queued' THEN 1 ELSE 2 END,
                            priority ASC, created_at DESC LIMIT ?""", (limit,)).fetchall()


def job(job_id: str):
    with conn() as c:
        return c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()


def next_job():
    with conn() as c:
        return c.execute("""SELECT * FROM jobs WHERE status='queued'
                            ORDER BY priority ASC, created_at ASC LIMIT 1""").fetchone()


def update_job(job_id: str, **fields) -> None:
    allowed = {"status", "progress", "phase", "error", "cancel_requested",
               "started_at", "finished_at"}
    data = {k: v for k, v in fields.items() if k in allowed}
    if not data:
        return
    sql = ", ".join(f"{k}=?" for k in data)
    with conn() as c:
        c.execute(f"UPDATE jobs SET {sql} WHERE id=?", (*data.values(), job_id))


def add_job_event(job_id: str, message: str, level: str = "info") -> None:
    with conn() as c:
        c.execute("""INSERT INTO job_events(job_id,level,message,created_at)
                     VALUES(?,?,?,?)""", (job_id, level, message, now()))


def job_events(job_id: str, after: int = 0):
    with conn() as c:
        return c.execute("""SELECT * FROM job_events
                            WHERE job_id=? AND id>? ORDER BY id""",
                         (job_id, after)).fetchall()


def recover_interrupted_jobs() -> int:
    with conn() as c:
        rows = c.execute("SELECT id FROM jobs WHERE status='running'").fetchall()
        for row in rows:
            c.execute("""UPDATE jobs SET status='interrupted',
                         phase='Unterbrochen', finished_at=? WHERE id=?""",
                      (now(), row["id"]))
            c.execute("""INSERT INTO job_events(job_id,level,message,created_at)
                         VALUES(?,'warning','Durch Neustart unterbrochen',?)""",
                      (row["id"], now()))
        return len(rows)


def set_state(key: str, value: str) -> None:
    with conn() as c:
        c.execute("""INSERT INTO portal_state(key,value,updated_at) VALUES(?,?,?)
                     ON CONFLICT(key) DO UPDATE SET
                     value=excluded.value,updated_at=excluded.updated_at""",
                  (key, value, now()))


def get_state(key: str, default: str = "") -> str:
    with conn() as c:
        row = c.execute("SELECT value FROM portal_state WHERE key=?", (key,)).fetchone()
        return row[0] if row else default


def sources_all():
    with conn() as c:
        return c.execute("""SELECT s.*,COUNT(c.id) clip_count
                            FROM sources s LEFT JOIN clips c ON c.source_id=s.id
                            GROUP BY s.id ORDER BY s.created_at DESC""").fetchall()


def clips_all(limit: int = 200):
    with conn() as c:
        return c.execute("""SELECT c.*,s.title source_title,s.channel
                            FROM clips c JOIN sources s ON s.id=c.source_id
                            ORDER BY c.created_at DESC,c.score DESC LIMIT ?""",
                         (limit,)).fetchall()


def metrics_summary():
    with conn() as c:
        return c.execute("""SELECT COUNT(DISTINCT u.id) uploads,
                            COALESCE(SUM(m.views),0) views,
                            COALESCE(SUM(m.likes),0) likes,
                            COALESCE(SUM(m.comments),0) comments,
                            COALESCE(AVG(m.avg_watch_pct),0) avg_watch_pct
                            FROM uploads u LEFT JOIN metrics m ON m.upload_id=u.id""").fetchone()
