"""How each AI provider differs from plain OpenAI behaviour.

"OpenAI-compatible" is not yes/no. Each provider supports a different subset of
the OpenAI request format: one needs an extra field to switch thinking off,
another rejects some JSON modes, a local server may have no JSON mode at all.
A Profile writes those differences down as data, so the code that builds a
request (llm._build_request) reads them instead of hard-coding one provider.

The profile is chosen from the URL's HOST, i.e. the provider the request is
actually going to. It is never stored separately, so it cannot drift out of
step with the URL the key is paired with (see settings.resolve_provider).

Chunk C adds the preset list (labels, URLs, default models) for the Settings
dropdown alongside this. v1.1 adds Anthropic through its own SDK, not here:
its OpenAI-compatible endpoint rejects json_object mode and temperature < 1 on
current models (checked against Anthropic's docs, 2026-12-10).

LEARN: data-driven configuration, why behaviour differences belong in data
       rather than in if/else chains spread through the code.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from urllib.parse import urlparse


@dataclass(frozen=True)
class Profile:
    """What one provider accepts. Defaults are standard OpenAI behaviour."""
    # Supports response_format={"type": "json_object"}. If False, JSON is asked
    # for through the prompt only.
    json_object: bool = True
    # Accepts a `temperature` value. If False, leave the field out entirely
    # (some providers reject values they don't support rather than ignoring them).
    temperature: bool = True
    # Extra provider-specific fields merged into the request body, or None.
    # Read-only (MappingProxyType) so no caller can mutate a shared profile.
    extra_body: MappingProxyType | None = None
    # Where to check a key before saving it: a GET relative to the base URL that
    # needs a valid key. GET /models works for most providers and costs no tokens.
    key_check_path: str = "/models"
    # HTTP statuses from that check that mean "this key is refused". Anything
    # else (404, 5xx, offline) means the check couldn't run, not that it failed.
    refused_statuses: tuple[int, ...] = (401, 403)


DEFAULT_PROFILE = Profile()

PROFILES: dict[str, Profile] = {
    # Non-thinking mode: faster, cheaper, deterministic, right for parsing.
    "api.deepseek.com": Profile(
        extra_body=MappingProxyType({"thinking": {"type": "disabled"}})),
    "api.openai.com": DEFAULT_PROFILE,
    # OpenRouter's /models is PUBLIC: it answers 200 to any key or none, so it
    # would report a mistyped key as working. /key answers 401 to a bad key.
    "openrouter.ai": Profile(key_check_path="/key"),
    # Gemini's OpenAI-compatible endpoint answers a bad key with 400 ("Please
    # pass a valid API key"), not 401. JSON-mode support is still to be
    # confirmed with a live call before this preset ships.
    "generativelanguage.googleapis.com": Profile(refused_statuses=(400, 401, 403)),
}
# The key-check quirks above come from real replies to a fake key (2026-12-13).


def _host(base_url: str | None) -> str:
    return (urlparse(str(base_url or "")).hostname or "").lower()


def profile_for(base_url: str) -> Profile:
    """The profile for whichever provider `base_url` points at. Unknown hosts
    (a Custom provider) get standard OpenAI behaviour."""
    return PROFILES.get(_host(base_url), DEFAULT_PROFILE)


# --- presets: what the Settings dropdown offers ------------------------------

@dataclass(frozen=True)
class Preset:
    """One entry in the provider dropdown. UI convenience only: what actually
    governs a request is the saved URL (and the Profile looked up from it)."""
    id: str
    label: str
    base_url: str
    key_url: str              # where to get a key, linked from the pane
    # Default model names, or "" to pick from the provider's live list. Only
    # DeepSeek has defaults: hard-coding other providers' model names into a
    # shipped exe means they go stale while friends keep running old versions.
    cheap: str = ""
    quality: str = ""
    # True once a real call has been made through this preset. The pane shows
    # an "untested" note for the rest until each gets its live check.
    verified: bool = False


PRESETS: tuple[Preset, ...] = (
    Preset("deepseek", "DeepSeek", "https://api.deepseek.com",
           "https://platform.deepseek.com/api_keys",
           cheap="deepseek-flash", quality="deepseek-v4-pro", verified=True),
    Preset("openai", "OpenAI", "https://api.openai.com/v1",
           "https://platform.openai.com/api-keys"),
    Preset("google", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai",
           "https://aistudio.google.com/apikey"),
    Preset("openrouter", "OpenRouter", "https://openrouter.ai/api/v1",
           "https://openrouter.ai/keys"),
)


def preset_for(base_url: str | None) -> str | None:
    """Which preset a saved URL corresponds to: its id, "custom" for any other
    host, or None when no provider is configured."""
    if not base_url:
        return None
    host = _host(base_url)
    return next((p.id for p in PRESETS if _host(p.base_url) == host), "custom")
