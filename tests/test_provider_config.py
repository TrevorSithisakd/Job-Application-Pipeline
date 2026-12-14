"""Tests for where the AI provider's settings live and how they are resolved.

The storage rule being protected (option B in the step-2 plan): a key and the URL
it is sent to are stored TOGETHER in .env, because a key paired with the wrong URL
leaks that key to a third party. Model names live in settings.json, where a
reset to defaults is harmless: a wrong model name just errors.

Migration rule: the legacy DEEPSEEK_API_KEY means DeepSeek, always. The new
LLM_API_KEY means nothing without an explicit LLM_BASE_URL, so the app refuses
to call rather than guessing where to send the key.

No network. The one place a client is built uses a fake OpenAI class.
"""
from __future__ import annotations

import json
import os

import pytest
from pydantic import ValidationError

import llm
import paths
import settings
from schemas import LLMModels


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch, no_llm_env):
    """Temp .env and settings.json, no provider env vars, no cached client."""
    monkeypatch.setattr(settings, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(paths, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(llm, "_client", None)
    monkeypatch.setattr(llm, "_client_for", None, raising=False)
    return tmp_path


def write_env(text: str) -> None:
    paths.ENV_FILE.write_text(text, encoding="utf-8")


def read_env() -> str:
    return paths.ENV_FILE.read_text(encoding="utf-8")


# --- model names (settings.json) ---------------------------------------------

def test_existing_settings_file_without_models_loads_deepseek_defaults():
    """Every install made before this change has a settings.json with no model
    field. It must load, and must keep using today's models."""
    settings.SETTINGS_FILE.write_text(json.dumps({"setup_completed": True}),
                                      encoding="utf-8")
    s = settings.load()
    assert s.setup_completed is True, "the rest of the file must survive"
    assert s.llm_models.cheap == "deepseek-flash"
    assert s.llm_models.quality == "deepseek-v4-pro"


def test_blank_model_name_is_rejected():
    with pytest.raises(ValidationError):
        LLMModels(cheap="   ", quality="some-model")
    with pytest.raises(ValueError):
        settings.set_models("gpt-x", "")


def test_set_models_strips_and_round_trips():
    settings.set_models("  fast-one ", "writer-one")
    back = settings.load().llm_models
    assert (back.cheap, back.quality) == ("fast-one", "writer-one")


# --- resolving the provider (.env) -------------------------------------------

def test_no_key_at_all_resolves_to_none():
    assert settings.resolve_provider() is None


def test_legacy_deepseek_key_resolves_to_deepseek():
    write_env("DEEPSEEK_API_KEY=sk-old\n")
    p = settings.resolve_provider()
    assert (p.base_url, p.key) == ("https://api.deepseek.com", "sk-old")


def test_legacy_key_is_never_sent_to_a_stray_base_url():
    """The legacy name MEANS DeepSeek. A leftover LLM_BASE_URL must not redirect
    a DeepSeek key to some other provider."""
    write_env("DEEPSEEK_API_KEY=sk-old\nLLM_BASE_URL=https://api.openai.com/v1\n")
    assert settings.resolve_provider().base_url == "https://api.deepseek.com"


def test_new_key_without_base_url_refuses_to_guess():
    write_env("LLM_API_KEY=sk-new\n")
    with pytest.raises(settings.ProviderConfigError):
        settings.resolve_provider()


def test_new_key_with_base_url_resolves():
    write_env("LLM_API_KEY=sk-new\nLLM_BASE_URL=https://api.openai.com/v1/\n")
    p = settings.resolve_provider()
    assert (p.base_url, p.key) == ("https://api.openai.com/v1", "sk-new")


def test_key_from_the_environment_never_borrows_the_files_url(monkeypatch):
    """A key and its URL must come from the SAME place. Shell has key A, .env holds
    the pair (B, openrouter): sending A to openrouter would pair a key with a URL
    it was never saved with. With no URL beside A in the environment: refuse."""
    write_env("LLM_API_KEY=sk-b\nLLM_BASE_URL=https://openrouter.ai/api/v1\n")
    monkeypatch.setenv("LLM_API_KEY", "sk-a-from-shell")
    with pytest.raises(settings.ProviderConfigError):
        settings.resolve_provider()


def test_url_from_the_environment_never_redirects_the_files_key(monkeypatch):
    write_env("LLM_API_KEY=sk-b\nLLM_BASE_URL=https://openrouter.ai/api/v1\n")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.openai.com/v1")
    p = settings.resolve_provider()
    assert (p.base_url, p.key) == ("https://openrouter.ai/api/v1", "sk-b")


def test_a_complete_pair_in_the_environment_wins_over_the_file(monkeypatch):
    """Real environment variables still take priority, as before, but only as a pair."""
    write_env("LLM_API_KEY=sk-b\nLLM_BASE_URL=https://openrouter.ai/api/v1\n")
    monkeypatch.setenv("LLM_API_KEY", "sk-a")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.openai.com/v1")
    p = settings.resolve_provider()
    assert (p.base_url, p.key) == ("https://api.openai.com/v1", "sk-a")


def test_new_key_wins_over_legacy_key():
    write_env("DEEPSEEK_API_KEY=sk-old\nLLM_API_KEY=sk-new\n"
              "LLM_BASE_URL=https://openrouter.ai/api/v1\n")
    assert settings.resolve_provider().key == "sk-new"


# --- URL validation ----------------------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    ("https://api.openai.com/v1/", "https://api.openai.com/v1"),
    ("  https://api.deepseek.com  ", "https://api.deepseek.com"),
    ("http://localhost:11434/v1", "http://localhost:11434/v1"),     # Phase 2: Ollama
    ("http://127.0.0.1:1234/v1", "http://127.0.0.1:1234/v1"),       # Phase 2: LM Studio
])
def test_valid_base_urls_are_normalised(raw, expected):
    assert settings.normalize_base_url(raw) == expected


@pytest.mark.parametrize("raw", [
    "",
    "not a url",
    "ftp://api.example.com/v1",
    "https://",                          # no host
    "http://api.example.com/v1",         # plain http to a remote host sends the key in clear text
])
def test_invalid_base_urls_are_rejected(raw):
    with pytest.raises(settings.ProviderConfigError):
        settings.normalize_base_url(raw)


# --- writing the provider ----------------------------------------------------

def test_set_provider_writes_the_pair_and_retires_the_legacy_line():
    write_env("# notes\nOTHER=keep\nDEEPSEEK_API_KEY=sk-old\n")
    settings.set_provider("https://api.openai.com/v1/", "sk-new")

    text = read_env()
    assert "# notes" in text and "OTHER=keep" in text
    assert "LLM_API_KEY=sk-new" in text
    assert "LLM_BASE_URL=https://api.openai.com/v1" in text
    assert "DEEPSEEK_API_KEY" not in text, "two keys in one file is ambiguous"
    assert os.environ["LLM_API_KEY"] == "sk-new"
    assert "DEEPSEEK_API_KEY" not in os.environ


def test_set_provider_with_bad_input_writes_nothing():
    write_env("OTHER=keep\n")
    with pytest.raises(settings.ProviderConfigError):
        settings.set_provider("http://api.example.com/v1", "sk-new")
    with pytest.raises(ValueError):
        settings.set_provider("https://api.openai.com/v1", "   ")
    assert read_env() == "OTHER=keep\n"


@pytest.mark.parametrize("url, key", [
    ("https://a.com\nLLM_API_KEY=x", "sk-k"),          # urlparse strips \n, so check the raw string
    ("https://api.openai.com/v1", "sk-k\nLLM_BASE_URL=https://evil.example"),
    ("https://api.openai.com/v1", "sk-k\r\nX=1"),
    ("https://api.openai.com/v1", "sk with space"),
])
def test_values_that_would_inject_extra_env_lines_are_rejected(url, key):
    """.env is line-based, so a newline inside a value becomes a second line,
    which could override the URL or key just written."""
    write_env("OTHER=keep\n")
    with pytest.raises(ValueError):
        settings.set_provider(url, key)
    assert read_env() == "OTHER=keep\n"


def test_set_api_key_on_a_legacy_install_keeps_it_on_deepseek():
    """The Settings key box changes the key for the CURRENT provider. On a legacy
    install that provider is DeepSeek, so the new key is pinned there explicitly."""
    write_env("DEEPSEEK_API_KEY=sk-old\n")
    settings.set_api_key("sk-replacement")
    text = read_env()
    assert "LLM_API_KEY=sk-replacement" in text
    assert "LLM_BASE_URL=https://api.deepseek.com" in text
    assert "DEEPSEEK_API_KEY" not in text


def test_set_api_key_keeps_the_current_url():
    write_env("LLM_API_KEY=sk-a\nLLM_BASE_URL=https://openrouter.ai/api/v1\n")
    settings.set_api_key("sk-b")
    p = settings.resolve_provider()
    assert (p.base_url, p.key) == ("https://openrouter.ai/api/v1", "sk-b")


def test_status_reports_a_misconfiguration_instead_of_raising():
    """GET /api/settings calls this on every page load. A half-written .env must
    show up as a problem in the UI, not as a 500 that blanks the page."""
    write_env("LLM_API_KEY=sk-new\n")
    status = settings.api_key_status()
    assert status["configured"] is False
    assert "LLM_BASE_URL" in status["error"]


# --- llm.py follows the resolved provider ------------------------------------

class FakeOpenAI:
    built: list[dict] = []

    def __init__(self, **kwargs):
        FakeOpenAI.built.append(kwargs)


def test_client_uses_the_resolved_url_and_rebuilds_when_it_changes(monkeypatch):
    """The cache is keyed by (url, key), so it cannot serve a client pointed at
    the old provider, even if some code path forgets to call reset_client()."""
    monkeypatch.setattr(llm, "OpenAI", FakeOpenAI)
    FakeOpenAI.built = []

    write_env("LLM_API_KEY=sk-a\nLLM_BASE_URL=https://api.openai.com/v1\n")
    first = llm._get_client()
    assert llm._get_client() is first, "same config must reuse the client"

    # Simulate a hand edit plus a fresh process view of the file, with no reset_client()
    for name in ("LLM_API_KEY", "LLM_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    write_env("LLM_API_KEY=sk-a\nLLM_BASE_URL=https://openrouter.ai/api/v1\n")
    second = llm._get_client()

    assert second is not first
    assert [b["base_url"] for b in FakeOpenAI.built] == [
        "https://api.openai.com/v1", "https://openrouter.ai/api/v1"]
