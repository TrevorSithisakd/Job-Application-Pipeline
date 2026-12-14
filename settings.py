"""Runtime configuration — the things the Setup pane writes.

TWO stores, because the two kinds of value want different homes:

  API key + the URL it is sent to -> .env    Always stored and read as a PAIR
                             (a key paired with the wrong URL leaks the key).
                             Already gitignored, and already what the README and
                             Privacy section promise. A complete pair in the real
                             environment still wins over the file.
  Everything else -> data/settings.json   Structured, non-secret, validated
                             through the pydantic models in schemas.py.

Why not put the key in settings.json too: one file that is sometimes a secret and
sometimes not is a file people leak. Keeping secrets in exactly one gitignored
place that already existed is less to explain and less to get wrong.

Reads are NOT cached. The web app edits these at runtime, and a cached copy would
serve stale config until restart — which is the whole problem this module exists
to fix. The files are a few KB; a read per call is free next to an LLM round trip.

LEARN: configuration vs secrets, validated settings boundaries, why import-time
       constants make software unconfigurable.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from dotenv import dotenv_values

import paths
from paths import APP_DIR, DATA_DIR, FACT_BANK_FILE, PROFILE_FILE
from schemas import AppSettings, EmailSource, LLMModels

# Written by the settings form, so it belongs with the user's data — not beside
# the code, which is read-only and temporary inside a packaged build.
SETTINGS_FILE = DATA_DIR / "data" / "settings.json"

KEY_NAME = "LLM_API_KEY"
URL_NAME = "LLM_BASE_URL"
LEGACY_KEY_NAME = "DEEPSEEK_API_KEY"     # pre-provider installs; always means DeepSeek
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
_LOOPBACK_HOSTS = ("localhost", "127.0.0.1")

# Example templates shipped WITH THE CODE (hence APP_DIR, not DATA_DIR). Used to
# tell "you filled this in" from "this is still the demo persona
# seed.ensure_files() dropped here".
PROFILE_EXAMPLE = APP_DIR / "data" / "profile.example.md"
FACT_BANK_EXAMPLE = APP_DIR / "data" / "fact_bank.example.md"


# --- structured settings -----------------------------------------------------

def load() -> AppSettings:
    """Current settings, or defaults.

    A corrupt or hand-mangled settings.json falls back to defaults rather than
    taking the app down: this file is edited by a form, the defaults are sane,
    and an unbootable app is a worse failure than a silently reset preference.
    (Contrast with the fact bank, where a silent default WOULD be worse — an
    empty fact bank yields a fabricated resume, so that one still raises.)
    """
    if not SETTINGS_FILE.exists():
        return AppSettings()
    try:
        return AppSettings.model_validate_json(
            SETTINGS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return AppSettings()


def save(settings: AppSettings) -> AppSettings:
    """Persist settings. Written via a temp file + replace so an interrupted
    write cannot leave a half-written JSON file that load() then silently
    discards as corrupt."""
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_FILE.with_suffix(".json.tmp")
    tmp.write_text(settings.model_dump_json(indent=2), encoding="utf-8")
    tmp.replace(SETTINGS_FILE)
    return settings


def set_models(cheap: str, quality: str) -> AppSettings:
    """Save which model each tier calls. Blank names raise (pydantic's
    ValidationError is a ValueError), so the API can answer 400."""
    s = load()
    s.llm_models = LLMModels(cheap=cheap, quality=quality)
    return save(s)


# --- AI provider: key + URL (.env) -------------------------------------------
#
# The key and the URL it is sent to are stored TOGETHER, in .env, and are always
# written together. If they could drift apart (say the URL lived in settings.json
# and that file got reset to defaults), the next call would send one provider's
# key to another provider's servers.
#
# Migration: installs from before this change have only DEEPSEEK_API_KEY. That
# legacy name means DeepSeek, always. The new LLM_API_KEY has no implied
# destination, so without LLM_BASE_URL the app refuses to call at all.

class ProviderConfigError(ValueError):
    """The provider settings are unusable: bad URL, or a key with no URL.
    A ValueError, so the API layer's existing `except ValueError -> 400` holds."""


@dataclass(frozen=True)
class Provider:
    base_url: str
    key: str
    key_name: str          # which env var supplied the key (for status display)


def _env_line(name: str) -> re.Pattern:
    return re.compile(rf"^\s*(export\s+)?{re.escape(name)}\s*=", re.IGNORECASE)


def _write_env(values: dict[str, str], remove: tuple[str, ...] = ()) -> None:
    """Set some .env variables and delete others, preserving every other line.

    Rewrites individual lines rather than regenerating the file, because .env is
    hand-edited and may hold comments or unrelated variables that a blind
    overwrite would destroy. A second line for the same name is dropped, so the
    file never holds two competing values.

    Also updates os.environ with the same values, as a complete pair.
    resolve_provider checks the environment before the file, so a stale pair
    there (from the shell, or an earlier save) would otherwise keep winning for
    the life of the process and the Settings pane would look broken. Writing
    both names together means the environment can never hold half of one pair
    and half of another.
    """
    lines = (paths.ENV_FILE.read_text(encoding="utf-8").splitlines()
             if paths.ENV_FILE.exists() else [])
    managed = {name: _env_line(name) for name in (*values, *remove)}
    pending = dict(values)
    out = []
    for line in lines:
        name = next((n for n, rx in managed.items() if rx.match(line)), None)
        if name is None:
            out.append(line)
        elif name in pending:
            out.append(f"{name}={pending.pop(name)}")
        # else: a removed name, or a duplicate of one already written: drop it
    out.extend(f"{name}={value}" for name, value in pending.items())

    paths.ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    paths.ENV_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")
    for name, value in values.items():
        os.environ[name] = value
    for name in remove:
        os.environ.pop(name, None)

    # Drop llm.py's cached client. llm also keys its cache on (url, key), so
    # this is belt and braces. Imported here, not at module top: settings.py
    # must stay importable without a configured provider (api.py imports it at boot).
    import llm
    llm.reset_client()


def normalize_base_url(raw: str) -> str:
    """Validate and tidy a provider URL, or raise ProviderConfigError.

    https only, except plain http to this machine itself (localhost / 127.0.0.1),
    which Phase 2's local model servers need. Plain http to anywhere else would
    send the API key across the network in clear text.
    """
    url = (raw or "").strip().rstrip("/")
    # Check the raw string BEFORE urlparse: it silently strips \n, \r and \t,
    # so a value with a newline would pass validation and still be written.
    _reject_control_chars(url, "provider URL")
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ProviderConfigError(
            f"'{raw}' is not a valid provider URL. It should look like https://api.example.com/v1")
    if parts.scheme == "http" and parts.hostname not in _LOOPBACK_HOSTS:
        raise ProviderConfigError(
            "Use https:// for online providers. Plain http:// is only allowed for "
            "a model server on this computer (localhost).")
    return url


def resolve_provider() -> Provider | None:
    """Where calls go and with which key, or None if no key is set.

    The key and its URL are always taken from the SAME source. Sources are
    checked in order: the real environment first (as before, a variable set in
    the shell still wins), then .env. Within each, the new pair wins over the
    legacy key.

    Why not load_dotenv: it copies each .env variable into os.environ only where
    that name is not already set. So a shell with only LLM_API_KEY=A plus a .env
    holding the pair (B, URL2) used to resolve to A + URL2, sending a key to a
    URL it was never saved with. Reading the file directly keeps each pair
    intact.

    Re-reads .env on every call (no caching), because the Settings pane rewrites
    it at runtime.
    """
    file_vals = (dotenv_values(paths.ENV_FILE) if paths.ENV_FILE.exists() else {})
    for source_name, source in (("the environment", os.environ), (".env", file_vals)):
        key = _clean(source.get(KEY_NAME))
        if key:
            url = _clean(source.get(URL_NAME))
            if not url:
                raise ProviderConfigError(
                    f"{KEY_NAME} is set in {source_name} but {URL_NAME} is not, so there "
                    "is no way to know which provider the key belongs to. Choose your "
                    "provider again in Settings.")
            return Provider(normalize_base_url(url), key, KEY_NAME)
        legacy = _clean(source.get(LEGACY_KEY_NAME))
        if legacy:
            return Provider(DEEPSEEK_BASE_URL, legacy, LEGACY_KEY_NAME)
    return None


def _clean(value: str | None) -> str | None:
    return value.strip() if value and value.strip() else None


def _reject_control_chars(value: str, what: str) -> None:
    """.env is line-based: a newline inside a value becomes a second line that
    can override the URL or key just written. Keys and URLs never contain
    whitespace or control characters, so any of them means a bad paste."""
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ProviderConfigError(
            f"The {what} contains spaces or line breaks. Copy it again, without them.")


def set_provider(base_url: str, key: str) -> None:
    """Point the app at a provider: the URL and its key, written as a pair.
    Validates both BEFORE writing, so bad input leaves .env untouched."""
    url = normalize_base_url(base_url)
    key = (key or "").strip()
    if not key:
        raise ValueError("API key is empty.")
    _reject_control_chars(key, "API key")
    _write_env({URL_NAME: url, KEY_NAME: key}, remove=(LEGACY_KEY_NAME,))


def set_api_key(key: str) -> None:
    """Change the key for the CURRENT provider, keeping its URL.

    With no URL configured yet (a fresh install, or a legacy DeepSeek-only one),
    the current provider is DeepSeek, because that is all this app used to
    support. The URL is then written explicitly, so the key is never left
    without a destination.

    Goes through resolve_provider() rather than reading the env vars directly,
    so it applies exactly the same rules, including loading .env first. (Reading
    os.environ alone missed a URL that existed only in the file, and silently
    re-pointed the new key at DeepSeek.) A broken config (key with no URL)
    raises here too: guessing the destination is the one thing this must not do.
    """
    current = resolve_provider()
    url = current.base_url if current else DEEPSEEK_BASE_URL
    set_provider(url, key)


def api_key_status() -> dict:
    """What the Settings pane shows about the provider: whether a key is set, a
    masked preview, where it came from, and which URL it goes to. Never returns
    the key itself. It is a secret, and the pane only needs to confirm which one
    is loaded.

    `source` matters: when the key comes from a real environment variable (set in
    the shell or system settings), writing .env will NOT change what the app
    uses, so the UI has to say so instead of silently doing nothing.

    A broken config is reported as `error`, never raised: this runs on every
    page load, and a 500 there would blank the very page that fixes it.
    """
    try:
        provider = resolve_provider()
    except ProviderConfigError as e:
        return {"configured": False, "masked": "", "source": None,
                "base_url": None, "error": str(e)}
    if provider is None:
        return {"configured": False, "masked": "", "source": None, "base_url": None}

    file_val = (dotenv_values(paths.ENV_FILE).get(provider.key_name)
                if paths.ENV_FILE.exists() else None)
    source = "env-file" if file_val == provider.key else "environment"

    key = provider.key
    masked = f"{key[:6]}…{key[-4:]}" if len(key) > 12 else "set"
    return {"configured": True, "masked": masked, "source": source,
            "base_url": provider.base_url}


# --- profile / fact bank markdown -------------------------------------------

def _read_doc(path: Path, example: Path) -> dict:
    """One personal-data markdown file, plus whether it is still the shipped
    example. seed.ensure_files() copies the examples in on a bare deploy, so a
    file existing does NOT mean you have filled it in — and a fit score against
    the demo persona looks completely normal while meaning nothing."""
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    is_example = False
    if text and example.exists():
        is_example = text.strip() == example.read_text(encoding="utf-8").strip()
    return {"content": text, "exists": path.exists(), "is_example": is_example}


def _write_doc(path: Path, content: str) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return len(content)


def get_profile() -> dict:
    return _read_doc(PROFILE_FILE, PROFILE_EXAMPLE)


def set_profile(content: str) -> int:
    return _write_doc(PROFILE_FILE, content)


def get_fact_bank() -> dict:
    return _read_doc(FACT_BANK_FILE, FACT_BANK_EXAMPLE)


def set_fact_bank(content: str) -> int:
    return _write_doc(FACT_BANK_FILE, content)


# --- first-run setup gate ----------------------------------------------------

def required_items() -> dict[str, bool]:
    """Which of the four things the wizard insists on are in place RIGHT NOW.

    A document counts only if it has real content AND differs from its shipped
    template: seed.ensure_files() copies the example in on first boot, so "the
    file exists" is true on every fresh install and means nothing.

    credentials_ready() is imported lazily (same reason as llm above) and looked
    up through the module, so tests can swap it for a switch.
    """
    from stages import ingest

    def filled_in(doc: dict) -> bool:
        return bool(doc["content"].strip()) and not doc["is_example"]

    return {
        "key": api_key_status()["configured"],
        "profile": filled_in(get_profile()),
        "fact_bank": filled_in(get_fact_bank()),
        "gmail": ingest.credentials_ready(),
    }


def mark_setup_complete() -> AppSettings:
    s = load()
    s.setup_completed = True
    return save(s)


def setup_status() -> dict:
    """Should the app open on the wizard or the board?

    Returns {"completed": bool, "required": {item: bool}, "missing": [item, ...]}.

    `completed` is a LATCH, not a live check: once the saved flag is set it stays
    set, so a Gmail token that expires next week shows a banner instead of
    throwing the user back into the wizard they already finished.

    An install that already has all four items has, in effect, done the setup —
    so it is marked complete on the spot rather than being walked through a
    wizard that would ask it for nothing. That is a write during a GET, which is
    normally worth avoiding, but it is idempotent: running it twice leaves the
    same flag set, so a duplicated or retried request changes nothing.

    `required` stays live even after completion. It is what the Settings pane and
    the "Reconnect Gmail" banner read to show what is currently broken.
    """
    required = required_items()
    completed = load().setup_completed

    if not completed and all(required.values()):
        mark_setup_complete()
        completed = True

    return {
        "completed": completed,
        "required": required,
        "missing": [item for item, ok in required.items() if not ok],
    }


# --- email sources -----------------------------------------------------------

# The senders the app shipped with, before the list was configurable. Still the
# fallback when nothing is configured, so behaviour is unchanged until you set up
# your own — a fresh install ingests exactly what it did before.
DEFAULT_SOURCES = [
    "jobalerts-noreply@linkedin.com",
    "jobs-noreply@linkedin.com",
    "jobs-listings@linkedin.com",
    "notifications@us.greenhouse-jobs.com",
    "seek.com.au",
    "indeed.com",
    "jobs2web.com",
]


def default_sources() -> list[EmailSource]:
    return [EmailSource(value=v, origin="default") for v in DEFAULT_SOURCES]


def sender_values() -> list[str]:
    """The enabled senders for the Gmail query, falling back to the built-in list.

    The fallback is deliberate: an empty list would build `from:()` and match
    NOTHING, so an unconfigured install would silently ingest zero emails and
    look like the pipeline was broken.
    """
    s = load()
    enabled = s.enabled_sources()
    return enabled or list(DEFAULT_SOURCES)


def set_sources(sources: list[EmailSource]) -> AppSettings:
    """Replace the sender list, de-duplicated by normalised value (first wins, so
    the order the UI sent them in is preserved)."""
    seen: set[str] = set()
    unique: list[EmailSource] = []
    for src in sources:
        if src.value in seen:
            continue
        seen.add(src.value)
        unique.append(src)

    s = load()
    s.email_sources = unique
    s.sources_configured = True
    return save(s)
