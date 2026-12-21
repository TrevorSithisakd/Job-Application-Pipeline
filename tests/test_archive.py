from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from jobpipe import db
from jobpipe.schemas import Job

NOW = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)


def _stamp(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(db, "RESUMES_DIR", tmp_path / "resumes")
    db.init()


def _add(title: str, company: str = "Co") -> int:
    return db.upsert_job("msg", Job(source="manual", company=company, title=title,
                                    jd_text="jd"))


def _ids(rows: list[dict]) -> set[int]:
    return {r["id"] for r in rows}


def _force(job_id: int, **cols) -> None:
    sets = ", ".join(f"{k} = ?" for k in cols)
    with sqlite3.connect(db.DB_PATH) as c:
        c.execute(f"UPDATE jobs SET {sets} WHERE id = ?", (*cols.values(), job_id))


def test_archived_jobs_leave_the_default_listing(temp_db):
    keep, gone = _add("Keep"), _add("Gone")
    assert db.archive_jobs([gone]) == 1
    assert _ids(db.all_jobs()) == {keep}
    assert _ids(db.all_jobs(archived=True)) == {gone}


def test_archiving_twice_counts_once(temp_db):
    j = _add("A")
    db.archive_jobs([j])
    assert db.archive_jobs([j]) == 0


def test_unarchive_restores_original_status(temp_db):
    j = _add("A")
    db.set_status(j, "interviewing")
    db.archive_jobs([j])
    assert db.unarchive_jobs([j]) == 1
    row = db.get_job_row(j)
    assert row["archived_at"] is None
    assert row["status"] == "interviewing"


def test_archived_job_stays_archived_when_reingested(temp_db):
    j = _add("Data Scientist")
    db.archive_jobs([j])
    assert _add("Data Scientist") == j
    assert db.get_job_row(j)["archived_at"] is not None
    assert _ids(db.all_jobs()) == set()


def test_delete_jobs_removes_rows_resumes_and_files(temp_db):
    a, b, keep = _add("A"), _add("B"), _add("Keep")
    for j in (a, b):
        folder = db.RESUMES_DIR / str(j)
        folder.mkdir(parents=True)
        (folder / "v1.json").write_text("{}", encoding="utf-8")
        with sqlite3.connect(db.DB_PATH) as c:
            c.execute("INSERT INTO resumes (job_id, version, file_path) VALUES (?, 1, ?)",
                      (j, str(folder / "v1.json")))
    assert db.delete_jobs([a, b, 9999]) == 2
    assert _ids(db.all_jobs()) == {keep}
    assert db.resumes_for_job(a) == [] and db.resumes_for_job(b) == []
    assert not (db.RESUMES_DIR / str(a)).exists()
    assert not (db.RESUMES_DIR / str(b)).exists()


def test_delete_jobs_with_empty_list_is_a_no_op(temp_db):
    _add("A")
    assert db.delete_jobs([]) == 0
    assert len(db.all_jobs()) == 1


def test_set_status_stamps_status_changed_at(temp_db):
    j = _add("A")
    assert db.get_job_row(j)["status_changed_at"] is None
    db.set_status(j, "rejected")
    assert db.get_job_row(j)["status_changed_at"] is not None


def test_set_status_to_same_status_keeps_the_original_stamp(temp_db):
    j = _add("A")
    db.set_status(j, "rejected")
    _force(j, status_changed_at="2020-01-01 00:00:00")
    db.set_status(j, "rejected")
    assert db.get_job_row(j)["status_changed_at"] == "2020-01-01 00:00:00"


def test_set_status_many_moves_every_job(temp_db):
    a, b, c = _add("A"), _add("B"), _add("C")
    assert db.set_status_many([a, b], "applied") == 2
    assert db.get_job_row(a)["status"] == "applied"
    assert db.get_job_row(b)["status"] == "applied"
    assert db.get_job_row(c)["status"] == "interested"
    assert db.get_job_row(a)["status_changed_at"] is not None


def test_sweep_archives_only_long_rejected_roles(temp_db):
    old_rej, new_rej, old_applied, already = (_add("Old"), _add("New"),
                                             _add("Applied"), _add("Already"))
    for j in (old_rej, new_rej, already):
        db.set_status(j, "rejected")
    db.set_status(old_applied, "applied")
    _force(old_rej, status_changed_at=_stamp(NOW - timedelta(days=21)))
    _force(new_rej, status_changed_at=_stamp(NOW - timedelta(days=5)))
    _force(old_applied, status_changed_at=_stamp(NOW - timedelta(days=60)))
    _force(already, status_changed_at=_stamp(NOW - timedelta(days=60)),
           archived_at="2026-01-01 00:00:00")

    assert db.sweep_rejected(days=20, now=NOW) == 1
    assert db.get_job_row(old_rej)["archived_at"] == _stamp(NOW)
    assert db.get_job_row(new_rej)["archived_at"] is None
    assert db.get_job_row(old_applied)["archived_at"] is None
    assert db.get_job_row(already)["archived_at"] == "2026-01-01 00:00:00"


def test_sweep_includes_the_exact_boundary_day(temp_db):
    j = _add("Edge")
    db.set_status(j, "rejected")
    _force(j, status_changed_at=_stamp(NOW - timedelta(days=20)))
    assert db.sweep_rejected(days=20, now=NOW) == 1


def test_sweep_with_zero_days_is_disabled(temp_db):
    j = _add("A")
    db.set_status(j, "rejected")
    _force(j, status_changed_at=_stamp(NOW - timedelta(days=400)))
    assert db.sweep_rejected(days=0, now=NOW) == 0
    assert db.get_job_row(j)["archived_at"] is None


def test_sweep_falls_back_to_ingested_at_when_never_stamped(temp_db):
    old, fresh = _add("Old"), _add("Fresh")
    _force(old, status="rejected", status_changed_at=None,
           ingested_at=_stamp(NOW - timedelta(days=30)))
    _force(fresh, status="rejected", status_changed_at=None,
           ingested_at=_stamp(NOW - timedelta(days=2)))
    assert db.sweep_rejected(days=20, now=NOW) == 1
    assert db.get_job_row(old)["archived_at"] is not None
    assert db.get_job_row(fresh)["archived_at"] is None


def test_stats_exclude_archived_jobs_and_count_them_separately(temp_db):
    _add("Keep")
    gone = _add("Gone")
    db.archive_jobs([gone])
    s = db.stats()
    assert s["jobs"] == 1
    assert s["archived"] == 1


def test_migration_adds_archive_columns_to_an_old_database(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "old.db")
    with sqlite3.connect(db.DB_PATH) as c:
        c.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, email_id TEXT, "
                  "dedup_key TEXT UNIQUE, source TEXT, company TEXT, title TEXT, "
                  "jd_text TEXT, location TEXT, salary TEXT, deadline TEXT, url TEXT, "
                  "fit_score INTEGER, fit_rationale TEXT, track TEXT, "
                  "ingested_at TEXT DEFAULT CURRENT_TIMESTAMP)")
        c.execute("INSERT INTO jobs (dedup_key, company, title) VALUES ('k', 'Co', 'T')")
    db.init()
    db.init()
    with sqlite3.connect(db.DB_PATH) as c:
        cols = {r[1] for r in c.execute("PRAGMA table_info(jobs)")}
    assert {"archived_at", "status_changed_at"} <= cols
    assert len(db.all_jobs()) == 1


def test_restored_role_is_not_swept_again(temp_db):
    j = _add("Restored")
    db.set_status(j, "rejected")
    _force(j, status_changed_at=_stamp(NOW - timedelta(days=30)))
    assert db.sweep_rejected(days=20, now=NOW) == 1
    db.unarchive_jobs([j])
    assert db.sweep_rejected(days=20) == 0
    assert db.get_job_row(j)["archived_at"] is None


def test_migration_starts_a_fresh_window_for_existing_rejected_roles(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "old.db")
    with sqlite3.connect(db.DB_PATH) as c:
        c.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, email_id TEXT, "
                  "dedup_key TEXT UNIQUE, source TEXT, company TEXT, title TEXT, "
                  "jd_text TEXT, location TEXT, salary TEXT, deadline TEXT, url TEXT, "
                  "fit_score INTEGER, fit_rationale TEXT, track TEXT, missing_keywords TEXT, "
                  "status TEXT DEFAULT 'interested', "
                  "ingested_at TEXT DEFAULT CURRENT_TIMESTAMP)")
        c.execute("INSERT INTO jobs (dedup_key, company, title, status, ingested_at) "
                  "VALUES ('k', 'Co', 'T', 'rejected', '2020-01-01 00:00:00')")
    db.init()
    assert db.sweep_rejected(days=20) == 0
    assert db.get_job_row(1)["status_changed_at"] is not None


def test_sweep_with_absurd_days_does_not_crash(temp_db):
    j = _add("A")
    db.set_status(j, "rejected")
    assert db.sweep_rejected(days=10_000_000, now=NOW) == 0
