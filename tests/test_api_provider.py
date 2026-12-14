"""API tests for the minimal provider backend behind the new "AI provider" pane.

What exists (on purpose, minimal): save the provider (URL + key), save the
model names, list the provider's models, test both tiers, plus the preset list
and current provider in GET /api/settings. What does NOT exist yet: the
"verified" flag and the wizard gate. Those come later.

No network. Every provider call goes through a fake client or a stubbed call_llm.
"""
from __future__ import annotations

import httpx
import openai
import pytest
from fastapi.testclient import TestClient

import api
import db
import llm
import providers
import paths
import settings


@pytest.fixture
def client(tmp_path, monkeypatch, no_llm_env):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(paths, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(settings, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(llm, "_client", None)
    # Saving a provider checks the key with GET /models first. Every test gets
    # a fake that accepts any key, so no save ever reaches the network. The
    # key-check tests below swap in fakes that refuse or can't be reached.
    monkeypatch.setattr(llm, "_probe_client", lambda base_url, key: FakeClient(ids=["m"]))
    db.init()
    return TestClient(api.app)


def write_env(text: str) -> None:
    paths.ENV_FILE.write_text(text, encoding="utf-8")


def api_error(cls, status: int, message: str = "provider said no"):
    """A real openai exception, the way the SDK raises it after an HTTP error."""
    response = httpx.Response(status, request=httpx.Request("POST", "https://provider.test/v1"))
    return cls(message, response=response, body=None)


class FakeModels:
    def __init__(self, ids=None, error=None):
        self.ids, self.error = ids or [], error

    def list(self):
        if self.error:
            raise self.error
        return [type("Model", (), {"id": i}) for i in self.ids]


class FakeClient:
    def __init__(self, **kw):
        self.models = FakeModels(**kw)
        self.error = kw.get("error")
        self.paths = []                       # what the key check asked for

    def get(self, path, **kw):                # the SDK's generic GET, used by check_key
        self.paths.append(path)
        if self.error:
            raise self.error
        return {}


# --- GET /api/settings: presets + current provider ---------------------------

def test_settings_lists_presets_and_the_current_provider(client):
    write_env("DEEPSEEK_API_KEY=sk-legacy-key-123456\n")
    body = client.get("/api/settings").json()

    assert [p["id"] for p in body["presets"]] == ["deepseek", "openai", "google", "openrouter"]
    assert body["provider"]["preset"] == "deepseek"
    assert body["provider"]["base_url"] == "https://api.deepseek.com"
    assert body["provider"]["models"] == {"cheap": "deepseek-flash", "quality": "deepseek-v4-pro"}
    assert "sk-legacy-key-123456" not in str(body)


def test_an_unknown_host_is_reported_as_custom(client):
    write_env("LLM_API_KEY=sk-x\nLLM_BASE_URL=https://llm.mycompany.example/v1\n")
    assert client.get("/api/settings").json()["provider"]["preset"] == "custom"


def test_no_provider_yet_still_loads(client):
    provider = client.get("/api/settings").json()["provider"]
    assert provider["base_url"] is None and provider["preset"] is None


# --- PUT /api/settings/provider ----------------------------------------------

def test_saving_a_provider_writes_the_pair_and_never_echoes_the_key(client):
    r = client.put("/api/settings/provider",
                   json={"base_url": "https://api.openai.com/v1", "key": "sk-openai-secret-999"})
    assert r.status_code == 200
    env = paths.ENV_FILE.read_text(encoding="utf-8")
    assert "LLM_BASE_URL=https://api.openai.com/v1" in env and "LLM_API_KEY=sk-openai-secret-999" in env
    assert "sk-openai-secret-999" not in r.text
    assert r.json()["provider"]["preset"] == "openai"


def test_a_blank_key_keeps_the_saved_key_for_the_same_url(client):
    """Re-saving without re-pasting the key (e.g. after changing models) must work."""
    write_env("LLM_API_KEY=sk-kept\nLLM_BASE_URL=https://openrouter.ai/api/v1\n")
    r = client.put("/api/settings/provider", json={"base_url": "https://openrouter.ai/api/v1/", "key": ""})
    assert r.status_code == 200
    assert settings.resolve_provider().key == "sk-kept"


def test_a_blank_key_for_a_different_url_is_refused(client):
    """The saved key belongs to the OLD provider; reusing it would send it elsewhere."""
    write_env("LLM_API_KEY=sk-openrouter\nLLM_BASE_URL=https://openrouter.ai/api/v1\n")
    r = client.put("/api/settings/provider", json={"base_url": "https://api.openai.com/v1", "key": ""})
    assert r.status_code == 400
    assert settings.resolve_provider().base_url == "https://openrouter.ai/api/v1"


def test_an_invalid_url_is_a_400_with_the_reason(client):
    r = client.put("/api/settings/provider", json={"base_url": "http://remote.example/v1", "key": "sk-x"})
    assert r.status_code == 400
    assert "https" in r.json()["detail"]


# --- PUT /api/settings/models ------------------------------------------------

# --- the key check on save (GET /models, which costs no tokens) --------------

def probe_raising(monkeypatch, error):
    monkeypatch.setattr(llm, "_probe_client", lambda base_url, key: FakeClient(error=error))


@pytest.mark.parametrize("error", [
    api_error(openai.AuthenticationError, 401),
    api_error(openai.PermissionDeniedError, 403),
])
def test_a_key_the_provider_refuses_is_not_saved(client, monkeypatch, error):
    """A definite "no" from the provider blocks the save, so a bad key never
    reaches .env and the app never claims to be configured when it isn't."""
    probe_raising(monkeypatch, error)
    r = client.put("/api/settings/provider",
                   json={"base_url": "https://api.openai.com/v1", "key": "sk-wrong"})
    assert r.status_code == 400
    assert "key" in r.json()["detail"].lower()
    assert not paths.ENV_FILE.exists() or "sk-wrong" not in paths.ENV_FILE.read_text()


@pytest.mark.parametrize("error", [
    api_error(openai.NotFoundError, 404),            # server has no /models
    openai.APIConnectionError(request=httpx.Request("GET", "https://provider.test/v1/models")),
    api_error(openai.InternalServerError, 500),
])
def test_a_check_that_cannot_run_does_not_block_the_save(client, monkeypatch, error):
    """No /models, no internet, or a provider hiccup means the check couldn't
    run, not that the key is bad. The save goes through and says so."""
    probe_raising(monkeypatch, error)
    r = client.put("/api/settings/provider",
                   json={"base_url": "https://api.openai.com/v1", "key": "sk-maybe"})
    assert r.status_code == 200
    assert r.json()["key_checked"] is False
    assert "sk-maybe" in paths.ENV_FILE.read_text()


def test_an_accepted_key_is_reported_as_checked(client):
    r = client.put("/api/settings/provider",
                   json={"base_url": "https://api.openai.com/v1", "key": "sk-good"})
    assert r.status_code == 200
    assert r.json()["key_checked"] is True


# Provider quirks, from real replies to a fake key (curl, 2026-12-13):
#   OpenRouter: /models is PUBLIC (200 with any key or none); /key gives 401.
#   Google:     a bad key on /models gives 400 "Please pass a valid API key".

def test_most_providers_check_the_key_at_models():
    assert providers.profile_for("https://api.openai.com/v1").key_check_path == "/models"
    assert providers.profile_for("https://api.deepseek.com").key_check_path == "/models"


def test_openrouter_checks_the_key_at_its_key_endpoint(monkeypatch):
    """/models would accept ANY key on OpenRouter and report a typo as working."""
    probe = FakeClient()
    monkeypatch.setattr(llm, "_probe_client", lambda base_url, key: probe)
    assert llm.check_key("https://openrouter.ai/api/v1", "sk-or-x") is True
    assert probe.paths == ["/key"]


def test_google_400_counts_as_a_refused_key(client, monkeypatch):
    probe_raising(monkeypatch, api_error(openai.BadRequestError, 400, "Please pass a valid API key"))
    r = client.put("/api/settings/provider", json={
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "key": "bad"})
    assert r.status_code == 400
    assert "rejected this api key" in r.json()["detail"].lower()


def test_a_400_elsewhere_means_the_check_could_not_run(client, monkeypatch):
    """Only providers known to answer a bad key with 400 get that rule. For the
    rest, a 400 on a plain GET says nothing about the key, so the save goes on."""
    probe_raising(monkeypatch, api_error(openai.BadRequestError, 400))
    r = client.put("/api/settings/provider",
                   json={"base_url": "https://api.openai.com/v1", "key": "sk-maybe"})
    assert r.status_code == 200
    assert r.json()["key_checked"] is False


def test_the_key_check_goes_through_the_real_sdk(monkeypatch):
    """One check with the real OpenAI client (fake network) so the SDK call and
    the URL it builds are proven, not assumed from a fake."""
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    monkeypatch.setattr(llm, "_probe_client", lambda base_url, key: openai.OpenAI(
        api_key=key, base_url=base_url, max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(handler))))
    with pytest.raises(llm.KeyRefused):
        llm.check_key("https://openrouter.ai/api/v1", "sk-or-x")
    assert seen == ["https://openrouter.ai/api/v1/key"]


def test_the_key_check_fails_fast():
    """The SDK defaults to a 10-minute timeout and 2 retries. A Save button
    can't wait that long, so the probe client gets a short timeout and none."""
    probe = llm._probe_client("https://api.openai.com/v1", "sk-x")
    assert probe.max_retries == 0
    assert probe.timeout == llm.PROBE_TIMEOUT
    assert llm.PROBE_TIMEOUT <= 15


def test_saving_models_round_trips(client):
    assert client.put("/api/settings/models", json={"cheap": "fast-1", "quality": "write-1"}).status_code == 200
    assert client.get("/api/settings").json()["provider"]["models"] == {"cheap": "fast-1", "quality": "write-1"}


def test_a_blank_model_name_is_a_400(client):
    assert client.put("/api/settings/models", json={"cheap": " ", "quality": "write-1"}).status_code == 400


# --- GET /api/settings/provider/models ---------------------------------------

def test_models_are_listed_sorted(client, monkeypatch):
    monkeypatch.setattr(llm, "_get_client", lambda: FakeClient(ids=["zeta", "alpha", "mid"]))
    assert client.get("/api/settings/provider/models").json() == {"ok": True, "models": ["alpha", "mid", "zeta"]}


def test_a_rejected_key_is_explained_not_raised(client, monkeypatch):
    error = api_error(openai.AuthenticationError, 401)
    monkeypatch.setattr(llm, "_get_client", lambda: FakeClient(error=error))
    body = client.get("/api/settings/provider/models").json()
    assert body["ok"] is False and "rejected" in body["error"]


def test_listing_models_with_no_provider_says_so(client):
    body = client.get("/api/settings/provider/models").json()
    assert body["ok"] is False and "No AI provider" in body["error"]


# --- POST /api/settings/provider/test ----------------------------------------

def test_the_provider_test_checks_both_tiers_separately(client, monkeypatch):
    """A typo in only the writing model must show up as exactly that."""
    settings.set_models("good-fast", "typo-writer")

    def fake_call(system, user, tier="cheap", **kw):
        if tier == "quality":
            raise api_error(openai.NotFoundError, 404)
        return "OK"

    monkeypatch.setattr(llm, "call_llm", fake_call)
    body = client.post("/api/settings/provider/test").json()

    assert body["ok"] is False
    assert body["tiers"]["cheap"] == {"ok": True, "model": "good-fast", "reply": "OK"}
    assert body["tiers"]["quality"]["ok"] is False
    assert "typo-writer" in body["tiers"]["quality"]["error"]


def test_the_provider_test_passes_when_both_tiers_answer(client, monkeypatch):
    monkeypatch.setattr(llm, "call_llm", lambda *a, **k: "OK")
    body = client.post("/api/settings/provider/test").json()
    assert body["ok"] is True
    assert body["tiers"]["cheap"]["ok"] and body["tiers"]["quality"]["ok"]


# --- llm.describe_error: friendly messages -----------------------------------

@pytest.mark.parametrize("error, phrase", [
    (api_error(openai.AuthenticationError, 401), "rejected"),
    (api_error(openai.PermissionDeniedError, 403), "access"),
    (api_error(openai.RateLimitError, 429), "rate"),
    (openai.APITimeoutError(request=httpx.Request("POST", "https://x")), "too long"),
    (openai.APIConnectionError(request=httpx.Request("POST", "https://x")), "reach"),
    (api_error(openai.InternalServerError, 500), "500"),
])
def test_each_failure_gets_a_plain_english_message(error, phrase):
    assert phrase in llm.describe_error(error).lower()


def test_not_found_names_the_model():
    msg = llm.describe_error(api_error(openai.NotFoundError, 404), model="gpt-typo")
    assert "gpt-typo" in msg
