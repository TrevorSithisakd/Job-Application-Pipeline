from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import api
import db
import llm
import paths
import pipeline
import settings
from schemas import FitScore, Job
from stages import extract, fitscore, ingest


@pytest.fixture
def client(tmp_path, monkeypatch, no_llm_env):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(db, "RESUMES_DIR", tmp_path / "resumes")
    monkeypatch.setattr(paths, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(settings, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(settings, "PROFILE_FILE", tmp_path / "profile.md")
    monkeypatch.setattr(settings, "FACT_BANK_FILE", tmp_path / "fact_bank.md")
    monkeypatch.setattr(llm, "_client", None)
    monkeypatch.setattr(ingest, "credentials_ready", lambda: False)
    db.init()
    return TestClient(api.app)


def _add(title: str) -> int:
    return db.upsert_job("m", Job(source="manual", company="Co", title=title, jd_text="jd"))


def _bulk(client, **body):
    return client.post("/api/jobs/bulk", json=body)


def _listed(client, archived: bool = False) -> set[int]:
    url = "/api/jobs?archived=true" if archived else "/api/jobs"
    return {r["id"] for r in client.get(url).json()}


def test_bulk_archive_then_unarchive(client):
    a, b, c = _add("A"), _add("B"), _add("C")
    r = _bulk(client, ids=[a, b], action="archive")
    assert r.status_code == 200 and r.json() == {"affected": 2}
    assert _listed(client) == {c}
    assert _listed(client, archived=True) == {a, b}

    r = _bulk(client, ids=[a], action="unarchive")
    assert r.json() == {"affected": 1}
    assert _listed(client) == {a, c}


def test_bulk_delete(client):
    a, b, c = _add("A"), _add("B"), _add("C")
    r = _bulk(client, ids=[a, c], action="delete")
    assert r.json() == {"affected": 2}
    assert _listed(client) == {b}
    assert db.get_job_row(a) is None


def test_bulk_status_move(client):
    a, b = _add("A"), _add("B")
    r = _bulk(client, ids=[a, b], action="status", status="rejected")
    assert r.json() == {"affected": 2}
    assert {db.get_job_row(j)["status"] for j in (a, b)} == {"rejected"}


@pytest.mark.parametrize("body", [
    {"ids": [], "action": "archive"},
    {"ids": [1], "action": "explode"},
    {"ids": [1], "action": "status", "status": "ghosted"},
    {"ids": [1], "action": "status"},
])
def test_bulk_rejects_bad_requests(client, body):
    _add("A")
    assert client.post("/api/jobs/bulk", json=body).status_code == 422


def test_single_status_update_rejects_unknown_status(client):
    a = _add("A")
    r = client.put(f"/api/jobs/{a}/status", json={"status": "ghosted"})
    assert r.status_code == 422
    assert db.get_job_row(a)["status"] == "interested"


def test_stats_report_archived_count(client):
    a, _ = _add("A"), _add("B")
    _bulk(client, ids=[a], action="archive")
    body = client.get("/api/stats").json()
    assert body["jobs"] == 1 and body["archived"] == 1


def test_auto_archive_days_defaults_to_20_and_round_trips(client):
    assert client.get("/api/settings").json()["auto_archive_rejected_days"] == 20
    r = client.put("/api/settings/archive", json={"auto_archive_rejected_days": 0})
    assert r.status_code == 200
    assert client.get("/api/settings").json()["auto_archive_rejected_days"] == 0


def test_auto_archive_days_rejects_negative(client):
    r = client.put("/api/settings/archive", json={"auto_archive_rejected_days": -1})
    assert r.status_code == 422


def test_app_startup_sweeps_old_rejected_roles(client):
    j = _add("Old")
    db.set_status(j, "rejected")
    old = (datetime.now(timezone.utc) - timedelta(days=40)).strftime("%Y-%m-%d %H:%M:%S")
    import sqlite3
    with sqlite3.connect(db.DB_PATH) as c:
        c.execute("UPDATE jobs SET status_changed_at = ? WHERE id = ?", (old, j))
    with TestClient(api.app):
        pass
    assert db.get_job_row(j)["archived_at"] is not None


def test_pipeline_run_sweeps_old_rejected_roles(client, monkeypatch):
    j = _add("Old")
    db.set_status(j, "rejected")
    old = (datetime.now(timezone.utc) - timedelta(days=40)).strftime("%Y-%m-%d %H:%M:%S")
    import sqlite3
    with sqlite3.connect(db.DB_PATH) as c:
        c.execute("UPDATE jobs SET status_changed_at = ? WHERE id = ?", (old, j))
    monkeypatch.setattr(ingest, "fetch_job_emails", lambda days: [])
    monkeypatch.setattr(extract, "extract", lambda body: [])
    monkeypatch.setattr(fitscore, "fit_score", lambda job: FitScore(score=1, rationale="x"))
    result = pipeline.run(days=1)
    assert db.get_job_row(j)["archived_at"] is not None
    assert result["archived"] == 1


def test_pipeline_run_respects_disabled_auto_archive(client, monkeypatch):
    client.put("/api/settings/archive", json={"auto_archive_rejected_days": 0})
    j = _add("Old")
    db.set_status(j, "rejected")
    import sqlite3
    with sqlite3.connect(db.DB_PATH) as c:
        c.execute("UPDATE jobs SET status_changed_at = '2000-01-01 00:00:00' WHERE id = ?", (j,))
    monkeypatch.setattr(ingest, "fetch_job_emails", lambda days: [])
    pipeline.run(days=1)
    assert db.get_job_row(j)["archived_at"] is None


def test_auto_archive_days_rejects_absurdly_large_values(client):
    r = client.put("/api/settings/archive", json={"auto_archive_rejected_days": 1_000_000})
    assert r.status_code == 422
    assert client.put("/api/settings/archive", json={"auto_archive_rejected_days": 3650}).status_code == 200


def test_app_still_starts_when_the_sweep_fails(client, monkeypatch):
    def broken(days, now=None):
        raise OverflowError("date value out of range")

    monkeypatch.setattr(db, "sweep_rejected", broken)
    with TestClient(api.app) as started:
        assert started.get("/api/health").status_code == 200
