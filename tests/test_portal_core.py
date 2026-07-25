from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from factory import db, jobs
from factory.portal import app


@pytest.fixture()
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    yield


def test_job_lifecycle_and_priority(isolated_db):
    slow = db.create_job("stats", priority=100)
    urgent = db.create_job("find", {"url": "https://example.test/video"}, priority=10)
    assert db.next_job()["id"] == urgent
    db.update_job(urgent, status="running", progress=25, phase="Analyse")
    row = db.job(urgent)
    assert row["status"] == "running"
    assert row["progress"] == 25
    assert json.loads(row["payload_json"])["url"].startswith("https://")
    assert slow != urgent


def test_recover_interrupted_jobs(isolated_db):
    job_id = db.create_job("stats")
    db.update_job(job_id, status="running")
    assert db.recover_interrupted_jobs() == 1
    assert db.job(job_id)["status"] == "interrupted"


def test_publish_pause_is_persistent(isolated_db):
    jobs.set_publishing_paused(True)
    assert jobs.publishing_paused()
    jobs.set_publishing_paused(False)
    assert not jobs.publishing_paused()


def test_session_expiry(isolated_db):
    user_id = db.create_portal_user("admin", "hash")
    db.create_session(user_id, "valid", "csrf",
                      (datetime.utcnow() + timedelta(minutes=5)).isoformat())
    db.create_session(user_id, "expired", "csrf",
                      (datetime.utcnow() - timedelta(minutes=5)).isoformat())
    assert db.portal_session("valid")["username"] == "admin"
    assert db.portal_session("expired") is None


def test_setup_authentication_and_csrf(isolated_db):
    client = TestClient(app)
    setup = client.post("/api/v1/auth/setup",
                        json={"username": "admin", "password": "a-secure-password"})
    assert setup.status_code == 200
    csrf = setup.json()["csrf"]
    assert client.get("/api/v1/system").status_code == 200
    assert client.post("/api/v1/system/publishing",
                       json={"paused": True}).status_code == 403
    changed = client.post("/api/v1/system/publishing",
                          json={"paused": True},
                          headers={"X-CSRF-Token": csrf})
    assert changed.status_code == 200
    assert changed.json()["paused"] is True
