"""Tests for skipping already-processed alert emails on re-runs.

A 7-day window re-sees mostly the same emails every run; without a record of
which Gmail messages were handled, each re-run paid one extract LLM call per
email even when every job in it was already scored.

The stages are faked at their module boundaries (ingest / extract / fitscore);
the DB is real, on a temp file.
"""
from __future__ import annotations

import pytest

from jobpipe import db, pipeline
from jobpipe.schemas import FitScore, Job
from jobpipe.stages import extract, fitscore, ingest


def _job(title: str, company: str = "Co") -> Job:
    return Job(source="seek-alert", company=company, title=title, jd_text="teaser")


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    db.init()


@pytest.fixture
def stages(monkeypatch, temp_db):
    """Two emails, each holding one job. Records every extract call."""
    emails = [("msg-1", "body one"), ("msg-2", "body two")]
    jobs = {"body one": [_job("Data Scientist")], "body two": [_job("ML Engineer")]}
    calls = {"extract": []}

    monkeypatch.setattr(ingest, "fetch_job_emails", lambda days: list(emails))

    def fake_extract(body):
        calls["extract"].append(body)
        return jobs[body]

    monkeypatch.setattr(extract, "extract", fake_extract)
    monkeypatch.setattr(fitscore, "fit_score",
                        lambda job: FitScore(score=70, rationale="ok"))
    return calls


# --- db helpers ----------------------------------------------------------------

def test_unseen_email_is_not_processed(temp_db):
    assert db.is_email_processed("msg-1") is False


def test_marked_email_is_processed(temp_db):
    db.mark_email_processed("msg-1", jobs_found=3)
    assert db.is_email_processed("msg-1") is True


def test_marking_twice_is_idempotent(temp_db):
    """A re-run that legitimately re-processes an email (e.g. a retried failure)
    must not crash on the primary key."""
    db.mark_email_processed("msg-1", jobs_found=0)
    db.mark_email_processed("msg-1", jobs_found=2)
    assert db.is_email_processed("msg-1") is True


# --- pipeline skip -----------------------------------------------------------

def test_rerun_skips_emails_that_were_fully_processed(stages):
    pipeline.run(days=7)
    assert len(stages["extract"]) == 2

    stages["extract"].clear()
    result = pipeline.run(days=7)

    assert stages["extract"] == [], "re-run paid for extraction again"
    assert result["already_seen"] == 2


def test_new_email_on_rerun_is_still_extracted(stages, monkeypatch):
    pipeline.run(days=7)
    stages["extract"].clear()

    monkeypatch.setattr(ingest, "fetch_job_emails", lambda days: [
        ("msg-1", "body one"), ("msg-3", "body two")])
    pipeline.run(days=7)

    assert stages["extract"] == ["body two"], "only the unseen email should be extracted"


def test_email_whose_extract_raised_is_retried_on_next_run(stages, monkeypatch):
    def broken_extract(body):
        stages["extract"].append(body)
        raise RuntimeError("llm down")

    monkeypatch.setattr(extract, "extract", broken_extract)
    pipeline.run(days=7)
    assert db.is_email_processed("msg-1") is False
    assert db.is_email_processed("msg-2") is False


def test_email_with_a_failed_fit_score_is_retried_on_next_run(stages, monkeypatch):
    def flaky_fit(job):
        if job.title == "ML Engineer":
            raise RuntimeError("rate limited")
        return FitScore(score=70, rationale="ok")

    monkeypatch.setattr(fitscore, "fit_score", flaky_fit)
    pipeline.run(days=7)
    assert db.is_email_processed("msg-1") is True
    assert db.is_email_processed("msg-2") is False


def test_email_with_no_jobs_is_marked_processed(stages, monkeypatch):
    monkeypatch.setattr(extract, "extract", lambda body: [])
    pipeline.run(days=7)
    assert db.is_email_processed("msg-1") is True
    assert db.is_email_processed("msg-2") is True
