"""ORCHESTRATOR — wires the four stages end to end. This is the `run one command`.

LEARN: pipeline composition, where errors are caught, run idempotency, logging.
"""
from __future__ import annotations
import db
import settings
from stages import ingest, extract, fitscore, tailor


def _email_is_done(extract_failed: bool, jobs_found: int, jobs_failed: int) -> bool:
    """Decide whether an email may be recorded as processed (and so SKIPPED on
    every later run that sees it).

    extract_failed: extract.extract raised (LLM down, unparseable output, ...)
    jobs_found:     how many jobs extraction returned (0 = not a posting email)
    jobs_failed:    how many of those jobs raised while being stored/scored

    Returning True is a one-way door: a skipped email is never extracted again,
    so any job inside it that didn't get scored stays unscored.
    """
    return not extract_failed and jobs_failed == 0


def run(days: int = 7, progress: dict | None = None) -> dict:
    """Ingest the last `days` days of alerts and score any NEW jobs.

    Two levels of skip keep re-runs fast and cheap (a 7-day re-ingest mostly
    re-sees the same emails): emails already handled are skipped before the
    extract call, and already-scored jobs are skipped before the fit-score call.
    `progress`, if given, is a shared dict the web app polls; we push
    {scored, skipped, message} onto it. Returns the counts.
    """
    db.init()
    if progress is not None:
        progress.update(message="fetching emails…")
    emails = ingest.fetch_job_emails(days=days)
    print(f"Fetched {len(emails)} emails.")

    scored = skipped = already_seen = 0
    for email_id, body in emails:
        if db.is_email_processed(email_id):
            already_seen += 1                       # handled on an earlier run
            continue

        # One email is often a DIGEST of many jobs, so extraction returns a list.
        # Isolate each email: application-status mail and newsletters extract to
        # [] (or raise), which is expected traffic, not a crash — one bad email
        # must not discard the whole run.
        try:
            jobs = extract.extract(body)            # stage 2 -> list[Job]
        except Exception as e:
            skipped += 1
            print(f"  [skip email] {email_id}: {type(e).__name__}: {e}")
            if _email_is_done(extract_failed=True, jobs_found=0, jobs_failed=0):
                db.mark_email_processed(email_id, jobs_found=0)
            continue
        if not jobs:
            print(f"  [no jobs] {email_id}")        # not a posting email

        # Then score each job independently: one bad posting must not sink the
        # other eleven in the same digest.
        jobs_failed = 0
        for job in jobs:
            try:
                job_id = db.upsert_job(email_id, job)   # store (idempotent per posting)
                if db.get_job_row(job_id).get("fit_score") is not None:
                    continue                            # already scored — skip (cheap re-runs)
                fit = fitscore.fit_score(job)           # stage 3
                db.set_fit(job_id, fit)                 # store
                scored += 1
                print(f"  [{fit.score:>3}] {job.company} - {job.title}")
                if progress is not None:
                    progress.update(scored=scored, skipped=skipped,
                                    message=f"{job.company} - {job.title}")
            except Exception as e:
                skipped += 1
                jobs_failed += 1
                print(f"  [skip job] {job.company} - {job.title}: {type(e).__name__}: {e}")
        # Resume stage is opt-in per job (it costs the quality model):
        # tailor.tailor_job(job_id) drafts, grounds, and renders a pending resume.

        if _email_is_done(extract_failed=False, jobs_found=len(jobs),
                          jobs_failed=jobs_failed):
            db.mark_email_processed(email_id, jobs_found=len(jobs))

    archived = db.sweep_rejected(settings.load().auto_archive_rejected_days)
    if progress is not None:
        progress.update(scored=scored, skipped=skipped, message="done")
    print(f"\nRun complete. {scored} scored, {skipped} skipped, "
          f"{already_seen} emails already processed.")
    print("Open the app: run_app.bat   (or: python run_app.py)")
    return {"scored": scored, "skipped": skipped, "already_seen": already_seen,
            "archived": archived}


if __name__ == "__main__":
    import sys
    _days = int(sys.argv[1]) if len(sys.argv) > 1 else 7
    run(days=_days)
