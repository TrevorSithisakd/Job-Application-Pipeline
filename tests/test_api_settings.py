"""End-to-end tests for the Setup endpoints, through the real FastAPI app.

The headline case is `test_app_boots_without_an_api_key`. Before the lazy-config
change, importing `api` with no key raised at import time: the server could not
start, so there was no way to reach a page that sets the key. That was the
chicken-and-egg this whole feature rests on, and it deserves a regression test.
"""
from __future__ import annotations

import io
import time

import pytest
from fastapi.testclient import TestClient

from jobpipe import api, db, llm, paths, settings
from jobpipe.schemas import FactBankDoc, FactItem, FactSection
from jobpipe.stages import factbank, ingest


@pytest.fixture
def client(tmp_path, monkeypatch, no_llm_env):
    """A fully isolated app: temp DB, temp settings, temp .env, no real key.

    `paths.ENV_FILE` is the one that matters. settings.resolve_provider() reads
    it for every key lookup, so if it still points at the developer's REAL .env,
    monkeypatch.delenv is undone the instant anything asks for the key — and
    every "without a key" test silently becomes a "with a key" test. That is why
    llm.py and settings.py both reach it through the module rather than taking
    their own `from paths import ENV_FILE` copy: one binding, one thing to patch.
    """
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(paths, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(settings, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(settings, "PROFILE_FILE", tmp_path / "profile.md")
    monkeypatch.setattr(settings, "FACT_BANK_FILE", tmp_path / "fact_bank.md")
    monkeypatch.setattr(settings, "PROFILE_EXAMPLE", tmp_path / "profile.example.md")
    monkeypatch.setattr(settings, "FACT_BANK_EXAMPLE", tmp_path / "fact_bank.example.md")
    # no_llm_env (conftest) has already removed every provider env var
    monkeypatch.setattr(llm, "_client", None)
    # Gmail is external state: the real credentials_ready() reads the developer's
    # token.json, so without this every needs/gate assertion would depend on
    # whether the machine running the tests happens to be signed in.
    monkeypatch.setattr(ingest, "credentials_ready", lambda: False)
    db.init()
    return TestClient(api.app)


@pytest.fixture(autouse=True)
def idle_background_jobs():
    """Reset the background-job singletons around every test.

    api._ingest/_rescore/_scan are module-level and refuse to start while a run
    is in flight. One test that accidentally kicks off a real run therefore makes
    the NEXT tests 409 and quietly do nothing — which is exactly how a single
    leaked API key turned into three unrelated failures. Each test gets an idle
    slot, and any thread it started is drained before the next one begins.
    """
    for job in (api._ingest, api._rescore, api._scan):
        job.state.update(running=False, done=True, error=None)
    yield
    for job in (api._ingest, api._rescore, api._scan):
        _drain(job)
        job.state.update(running=False, done=True, error=None)


def _drain(job, timeout=5.0):
    """Wait for a background job to finish, so its worker can't write into the
    next test's temp DB after monkeypatch has torn the paths down."""
    deadline = time.time() + timeout
    while job.running and time.time() < deadline:
        time.sleep(0.01)


def _wait(client, url, timeout=5.0):
    """Poll a /status endpoint until done.

    Sleeps. The first version spun on 100 back-to-back requests with no delay,
    which passed on a fast Linux box and raced on slower machines — a test that
    reports "0 scored" because the worker simply had not started yet.
    """
    deadline = time.time() + timeout
    status = client.get(url).json()
    while not status["done"] and time.time() < deadline:
        time.sleep(0.02)
        status = client.get(url).json()
    assert status["done"], f"{url} did not finish within {timeout}s"
    return status


# --- the blocker this feature rests on ---------------------------------------

def test_app_boots_without_an_api_key(client, monkeypatch):
    """Regression: `import llm` used to raise without a key, taking api.py down
    with it — so the server could not start and the Setup page was unreachable.
    (The client fixture clears every provider env var and points .env at a temp file.)"""
    monkeypatch.setattr(llm, "_client", None)
    assert llm.has_key() is False

    r = client.get("/api/settings")
    assert r.status_code == 200
    assert r.json()["needs"]["key"] is True


def test_calls_still_fail_loudly_without_a_key(tmp_path, monkeypatch, no_llm_env):
    """Deferring the check must not weaken it — a stage still fails immediately
    and says why, just at call time rather than import time.

    Now goes through the real resolution path (empty temp .env, no env vars)
    instead of stubbing _api_key, which _get_client no longer calls."""
    monkeypatch.setattr(paths, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(llm, "_client", None)
    with pytest.raises(RuntimeError, match="No AI provider"):
        llm._get_client()


# --- settings surface --------------------------------------------------------

def test_settings_never_returns_the_key_itself(client, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-supersecret-value-here")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.openai.com/v1")
    body = client.get("/api/settings").json()
    assert "sk-supersecret-value-here" not in str(body)
    assert body["key"]["configured"] is True


def test_health_and_settings_report_the_version(client):
    import jobpipe
    assert client.get("/api/health").json()["version"] == jobpipe.__version__
    assert client.get("/api/settings").json()["version"] == jobpipe.__version__


def test_needs_flags_drive_the_first_run_banner(client):
    needs = client.get("/api/settings").json()["needs"]
    assert needs == {"key": True, "profile": True, "fact_bank": True,
                     "resume_header": True, "gmail": True, "sources": True}


def test_resume_header_round_trips_and_clears_its_need(client):
    r = client.put("/api/settings/resume-header",
                   json={"name": "  Jane Doe ", "contact": "jane@example.com"})
    assert r.json() == {"name": "Jane Doe", "contact": "jane@example.com"}
    body = client.get("/api/settings").json()
    assert body["resume_header"] == {"name": "Jane Doe", "contact": "jane@example.com"}
    assert body["needs"]["resume_header"] is False


def test_tailor_without_a_resume_header_is_a_clear_400(client, monkeypatch):
    """Refused before any paid call, with a message that says where to fix it."""
    from jobpipe.stages import tailor as tailor_stage

    def no_llm(*a, **k):
        raise AssertionError("no LLM call may happen without a resume header")

    monkeypatch.setattr(tailor_stage, "call_structured", no_llm)
    job = client.post("/api/jobs", json={"company": "ACME", "title": "Analyst"}).json()
    r = client.post(f"/api/jobs/{job['id']}/tailor")
    assert r.status_code == 400
    assert "Settings" in r.json()["detail"]


# --- preferences and rubric --------------------------------------------------

def test_preferences_round_trip(client):
    r = client.put("/api/settings/preferences", json={
        "locations": ["Sydney"], "salary_floor": 110000,
        "must_have_skills": ["Python"], "remote_policy": "hybrid"})
    assert r.status_code == 200
    assert client.get("/api/settings").json()["preferences"]["locations"] == ["Sydney"]


def test_invalid_remote_policy_is_a_422(client):
    r = client.put("/api/settings/preferences", json={"remote_policy": "telepathic"})
    assert r.status_code == 422


def test_inverted_bands_are_rejected(client):
    r = client.put("/api/settings/rubric",
                   json={"strong_min": 50, "possible_min": 70})
    assert r.status_code == 422


def test_rubric_preview_reflects_unsaved_sliders(client):
    """The preview is what makes the sliders inspectable rather than a black box,
    so it must render the POSTed values, not the saved ones."""
    client.put("/api/settings/preferences", json={"locations": ["Perth"]})
    body = client.post("/api/settings/rubric/preview", json={
        "dimensions": [{"key": "skills", "label": "Skills", "weight": 90},
                       {"key": "salary", "label": "Salary", "weight": 10}],
        "strong_min": 88, "possible_min": 44,
        "extra_criteria": "Remote-first only."}).json()

    assert "Skills: 90% of the score" in body["prompt"]
    assert "88-100: strong match" in body["prompt"]
    assert "Remote-first only." in body["prompt"]
    assert "Perth" in body["prompt"], "saved preferences should still appear"
    # Preview must not persist.
    assert client.get("/api/settings").json()["rubric"]["strong_min"] == 75


def test_empty_rubric_body_resets_to_defaults(client):
    client.put("/api/settings/rubric", json={"strong_min": 90, "possible_min": 30,
                                             "extra_criteria": "x"})
    client.put("/api/settings/rubric", json={})
    saved = client.get("/api/settings").json()["rubric"]
    assert saved["strong_min"] == 75 and saved["extra_criteria"] == ""


# --- profile / fact bank -----------------------------------------------------

def test_profile_and_factbank_round_trip(client):
    client.put("/api/settings/profile", json={"content": "# me\n- Python"})
    assert client.get("/api/settings/profile").json()["content"] == "# me\n- Python"

    client.put("/api/settings/factbank", json={"content": "- Used pandas."})
    assert client.get("/api/settings/factbank").json()["content"] == "- Used pandas."
    assert client.get("/api/settings").json()["needs"]["fact_bank"] is False


def _docx_bytes(text="Jane Doe\nUsed scikit-learn."):
    import docx
    d = docx.Document()
    for line in text.splitlines():
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_factbank_extract_returns_markdown_without_saving(client, monkeypatch):
    """The grounding check treats the fact bank as ground truth, so an LLM
    writing that file unreviewed would let an extraction error certify itself as
    a verified resume claim. A human presses Save."""
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setattr(factbank, "call_structured", lambda *a, **k: FactBankDoc(
        name="Jane Doe", contact="jane@example.com",
        sections=[FactSection(heading="Skills", items=[FactItem(text="Python")])]))

    r = client.post("/api/settings/factbank/extract",
                    files={"file": ("cv.docx", _docx_bytes(), "application/octet-stream")})
    assert r.status_code == 200
    assert r.json()["saved"] is False
    assert "- Python" in r.json()["content"]
    # The name and contact are offered for the resume header, not saved.
    assert r.json()["resume_header"] == {"name": "Jane Doe", "contact": "jane@example.com"}
    assert settings.load().resume_header.name == ""
    # Nothing written to disk.
    assert client.get("/api/settings/factbank").json()["content"] == ""


def test_factbank_extract_rejects_wrong_file_type(client, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    r = client.post("/api/settings/factbank/extract",
                    files={"file": ("cv.txt", b"hello", "text/plain")})
    assert r.status_code == 400


def test_factbank_extract_without_a_key_is_a_clear_409(client, monkeypatch):
    # the client fixture has already cleared every provider env var
    monkeypatch.setattr(llm, "_client", None)
    r = client.post("/api/settings/factbank/extract",
                    files={"file": ("cv.docx", _docx_bytes(), "application/octet-stream")})
    assert r.status_code == 409
    assert "No AI provider" in r.json()["detail"]   # says what is missing, and where to fix it


# --- email sources -----------------------------------------------------------

def test_settings_show_the_sender_fallback_before_configuration(client):
    body = client.get("/api/settings").json()
    assert body["sources_configured"] is False
    assert body["effective_sources"] == settings.DEFAULT_SOURCES


def test_saving_senders_normalises_dedupes_and_marks_configured(client):
    r = client.put("/api/settings/senders", json={"sources": [
        {"value": "SEEK <Jobs@S.Seek.COM.AU>", "enabled": True, "origin": "scan"},
        {"value": "jobs@s.seek.com.au", "enabled": True, "origin": "manual"},
        {"value": "indeed.com", "enabled": False, "origin": "manual"}]})
    assert [s["value"] for s in r.json()["sources"]] == ["jobs@s.seek.com.au", "indeed.com"]
    assert r.json()["effective"] == ["jobs@s.seek.com.au"]
    assert client.get("/api/settings").json()["needs"]["sources"] is False


def test_scan_requires_gmail_authorisation(client, monkeypatch):
    """A browser fetch cannot complete Google's consent flow, so this has to be a
    clear message rather than a hang or a stack trace. The message now points at
    the in-app Connect Gmail button instead of a terminal command."""
    monkeypatch.setattr(ingest, "credentials_ready", lambda: False)
    r = client.post("/api/settings/senders/scan", json={"days": 90})
    assert r.status_code == 409
    assert "Connect Gmail" in r.json()["detail"]


def test_scan_runs_and_reports_results(client, monkeypatch):
    monkeypatch.setattr(ingest, "credentials_ready", lambda: True)
    monkeypatch.setattr(ingest, "discover_senders", lambda **kw: [
        {"domain": "seek.com.au", "address": "a@seek.com.au", "display_name": "SEEK",
         "count": 4, "sample_subjects": ["jobs"], "confidence": "heuristic",
         "already_added": False}])

    assert client.post("/api/settings/senders/scan", json={"days": 90}).json()["started"]
    status = _wait(client, "/api/settings/senders/scan/status")
    assert status["error"] is None
    assert status["senders"][0]["domain"] == "seek.com.au"


def test_scan_surfaces_a_worker_error_instead_of_hanging(client, monkeypatch):
    monkeypatch.setattr(ingest, "credentials_ready", lambda: True)

    def boom(**kw):
        raise RuntimeError("gmail exploded")

    monkeypatch.setattr(ingest, "discover_senders", boom)
    client.post("/api/settings/senders/scan", json={"days": 90})
    status = _wait(client, "/api/settings/senders/scan/status")
    assert "gmail exploded" in status["error"]
    assert status["running"] is False


# --- rescore -----------------------------------------------------------------

def _seed_job(company="ACME", scored=True):
    # Distinct companies matter: db.upsert_job dedupes on normalised
    # company + title, so two identical seeds would collapse into one row.
    from jobpipe.schemas import FitScore, Job
    jid = db.upsert_job("e1", Job(source="manual", company=company,
                                  title="Data Scientist", jd_text="jd"))
    if scored:
        db.set_fit(jid, FitScore(score=50, rationale="meh", track="none"))
    return jid


def test_rescore_estimate_counts_only_scored_jobs(client):
    _seed_job("ACME", scored=True)
    _seed_job("Globex", scored=False)
    assert client.get("/api/jobs/rescore/estimate?only_scored=true").json()["jobs"] == 1
    assert client.get("/api/jobs/rescore/estimate?only_scored=false").json()["jobs"] == 2


def test_rescore_without_a_key_is_refused_up_front(client, monkeypatch):
    _seed_job()
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr(llm, "_client", None)
    assert client.post("/api/jobs/rescore", json={"only_scored": True}).status_code == 409


def test_rescore_applies_the_new_criteria(client, monkeypatch):
    from jobpipe.schemas import FitScore
    jid = _seed_job()
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setattr(api.fitscore, "fit_score", lambda job: FitScore(
        score=91, rationale="now a strong match", track="none"))

    client.post("/api/jobs/rescore", json={"only_scored": True})
    status = _wait(client, "/api/jobs/rescore/status")
    assert status["error"] is None and status["scored"] == 1
    assert db.get_job_row(jid)["fit_score"] == 91


def test_one_bad_job_does_not_abandon_the_batch(client, monkeypatch):
    """Same isolation as pipeline.run(): a thin JD or a transient API error must
    not discard the rest of the run."""
    from jobpipe.schemas import FitScore
    _seed_job("Breaks Inc")
    _seed_job("Works Inc")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")

    def flaky(job):
        if job.company == "Breaks Inc":
            raise RuntimeError("transient")
        return FitScore(score=88, rationale="fine", track="none")

    monkeypatch.setattr(api.fitscore, "fit_score", flaky)
    client.post("/api/jobs/rescore", json={"only_scored": True})
    status = _wait(client, "/api/jobs/rescore/status")
    assert status["scored"] == 1 and status["skipped"] == 1


# --- setup gate (first run) --------------------------------------------------
# The wizard blocks the board until five things exist: a key, a real profile, a
# real fact bank, a name for the resume header, and Gmail access. It is a FIRST-RUN gate: once passed, losing
# one of them later (Gmail tokens expire weekly in Testing mode) must not lock
# you out of your own board again.

REQUIRED = {"key", "profile", "fact_bank", "resume_header", "gmail"}


@pytest.fixture
def gmail(monkeypatch):
    """Gmail auth as a switch. The real credentials_ready() reads the developer's
    token.json, so an unpatched "fresh install" test would pass on a clean clone
    and fail on a machine that has signed in — or the other way round."""
    state = {"ready": False}
    monkeypatch.setattr(ingest, "credentials_ready", lambda: state["ready"])
    return state


def _fill_required(client, gmail):
    """Everything the gate asks for. The provider is saved directly (the wizard's
    endpoint would check the key with a real provider); the rest goes through
    the same endpoints the wizard uses."""
    settings.set_provider("https://api.deepseek.com", "sk-test-0123456789")
    client.put("/api/settings/profile", json={"content": "# Me\nML engineer."})
    client.put("/api/settings/resume-header", json={"name": "Jane Doe", "contact": ""})
    client.put("/api/settings/factbank", json={"content": "- Built a forecasting model."})
    gmail["ready"] = True


def test_fresh_install_is_not_set_up(client, gmail):
    body = client.get("/api/setup/status").json()
    assert body["completed"] is False
    assert set(body["missing"]) == REQUIRED
    assert body["required"] == {k: False for k in REQUIRED}


def test_complete_is_refused_and_names_what_is_missing(client, gmail):
    settings.set_provider("https://api.deepseek.com", "sk-test-0123456789")
    r = client.post("/api/setup/complete")
    assert r.status_code == 409
    assert set(r.json()["detail"]["missing"]) == {"profile", "fact_bank", "resume_header", "gmail"}
    assert settings.load().setup_completed is False, "a refused complete must not persist"


def test_complete_succeeds_once_everything_is_in_place(client, gmail):
    _fill_required(client, gmail)
    r = client.post("/api/setup/complete")
    assert r.status_code == 200
    assert r.json()["completed"] is True
    assert settings.load().setup_completed is True


def test_example_or_blank_documents_do_not_count(client, gmail):
    """The copied template is byte-identical to the example, and a blank file is
    not a profile. Either one would score jobs against nobody in particular."""
    settings.PROFILE_EXAMPLE.write_text("# Demo persona", encoding="utf-8")
    client.put("/api/settings/profile", json={"content": "# Demo persona"})
    client.put("/api/settings/factbank", json={"content": "   \n"})
    required = client.get("/api/setup/status").json()["required"]
    assert required["profile"] is False
    assert required["fact_bank"] is False


def test_an_existing_install_is_let_straight_through(client, gmail):
    """Someone who set everything up before the wizard existed must never be
    walked through it: all four present on first look counts as done."""
    _fill_required(client, gmail)
    assert client.get("/api/setup/status").json()["completed"] is True
    assert settings.load().setup_completed is True, "should be remembered, not recomputed"


def test_losing_gmail_after_setup_does_not_reopen_the_gate(client, gmail):
    _fill_required(client, gmail)
    client.post("/api/setup/complete")
    gmail["ready"] = False                     # the weekly token expiry
    body = client.get("/api/setup/status").json()
    assert body["completed"] is True


def test_frontend_is_revalidated_on_every_load(client):
    # A stale cached styles.css made the 2026-12 UI migration look unapplied.
    for path in ("/", "/styles.css"):
        r = client.get(path)
        assert r.status_code == 200
        assert r.headers["cache-control"] == "no-cache"
