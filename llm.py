"""ONE inference wrapper. Every stage calls through here.

Provider: any OpenAI-compatible API (DeepSeek by default). The pieces:
    settings.resolve_provider()  where calls go + the key   (.env, as a pair)
    settings.load().llm_models   which model each tier uses  (settings.json)
    providers.profile_for(url)   what that provider accepts  (providers.py)
    _build_request(...)          combines them into one request (pure)
Nothing in the stages changes when the provider does.

Setup:
    1. Choose a provider and enter its key in the app's Settings, or put
       LLM_API_KEY + LLM_BASE_URL in .env yourself (a complete pair set as real
       env vars also works and wins over the file)
    2. python llm.py   # runs the smoke test at the bottom

The key is resolved LAZILY, on the first call — never at import. Reading it at
import made `import llm` raise without a key, which took `api.py` down with it:
the server couldn't boot, so there was no way to reach the page that sets the
key. Deferring it to call time keeps the error just as loud (a stage still fails
immediately and says why) without making the app unbootable.

LEARN: LLM API calls, structured/JSON output, temperature, retry+backoff,
       why deterministic stages use temperature=0, import-time vs call-time
       configuration.
"""
from __future__ import annotations
import time
from typing import Type, TypeVar
import openai
from openai import OpenAI
from pydantic import BaseModel

import providers
from providers import Profile
from schemas import LLMModels

T = TypeVar("T", bound=BaseModel)

NO_KEY_MESSAGE = (
    "No AI provider is set up. Choose a provider and add your API key in the "
    "app's Settings."
)

# Two tiers: "cheap" for high-volume parsing and scoring, "quality" for resume
# prose. The model names behind them live in settings.json (AppSettings.llm_models).

_client: OpenAI | None = None              # built on first use
_client_for: tuple[str, str] | None = None  # the (base_url, key) it was built with


def _provider():
    """Where calls go and with which key (settings.Provider), or None.
    settings.py owns the rules (legacy key, URL pairing, validation). This module
    only follows them. Imported lazily, matching settings' lazy import of llm."""
    import settings
    return settings.resolve_provider()


def _api_key() -> str | None:
    """The key in use, or None. Kept as a small helper for callers and tests."""
    provider = _provider()
    return provider.key if provider else None


def has_key() -> bool:
    """Cheap check for the UI: is this app configured enough to make a call?
    A half-written config (key with no URL) counts as no."""
    import settings
    try:
        return _provider() is not None
    except settings.ProviderConfigError:
        return False


def reset_client() -> None:
    """Drop the cached client so the next call rebuilds it. The cache is also
    keyed on (url, key), so a forgotten reset can no longer serve a stale client.
    This stays as an explicit way to start fresh."""
    global _client, _client_for
    _client = None
    _client_for = None


def _get_client() -> OpenAI:
    """The client for the CURRENT provider, rebuilt whenever its URL or key
    changes. Raises a clear error at the point of use if nothing is configured,
    and settings.ProviderConfigError if the config is broken."""
    global _client, _client_for
    provider = _provider()
    if provider is None:
        raise RuntimeError(NO_KEY_MESSAGE)
    wanted = (provider.base_url, provider.key)
    if _client is None or _client_for != wanted:
        _client = OpenAI(api_key=provider.key, base_url=provider.base_url)
        _client_for = wanted
    return _client


JSON_INSTRUCTION = "Respond with a single valid JSON object."


def _build_request(profile: Profile, models: LLMModels, system: str, user: str,
                   tier: str, temperature: float, json_mode: bool) -> dict:
    """Turn what a stage wants into what this provider accepts.

    PURE: no network, no globals, no file reads. Same inputs give the same
    dict, so every rule below is tested without a provider or a mock
    (tests/test_build_request.py is the spec). Returns the keyword arguments
    for client.chat.completions.create(**request).

    The rules (each one has tests):
      1. Model: tier "cheap" -> models.cheap, "quality" -> models.quality.
         Any other tier raises ValueError. A typo must fail loudly, not quietly
         fall back to the cheap model and degrade every resume.
      2. Messages: [system, user], in that order, with "role" and "content".
      3. JSON instruction: when json_mode is on and neither prompt already
         mentions "json" (any case), append "\\n\\n" + JSON_INSTRUCTION to the
         system prompt. OpenAI and DeepSeek both reject JSON mode unless the
         prompt says "json"; profiles without JSON mode still need the request.
      4. response_format {"type": "json_object"}: only when json_mode is on AND
         profile.json_object is True. Otherwise leave the key out.
      5. temperature: include it only when profile.temperature is True.
      6. extra_body: include it only when profile.extra_body is set, converted
         to a plain dict (the profile holds a read-only mapping, which is not
         JSON-serialisable, and this request is sent as JSON).
    """
    # Rule 1: which model name does this tier map to?
    if tier.lower() == "cheap":
        model = models.cheap
    elif tier.lower() == "quality":
        model = models.quality
    else:
        raise ValueError(f"unknown tier {tier!r} (expected 'cheap' or 'quality')")

    # Rule 3 (before the messages are built): add the JSON instruction if needed
    if json_mode and "json" not in f"{system} {user}".lower():
        system = f"{system}\n\n{JSON_INSTRUCTION}"

    # Rule 2: the conversation, system brief first, then the material
    request = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }

    # Rules 4-6: optional keys, added only when they apply
    if json_mode and profile.json_object:
        request["response_format"] = {"type": "json_object"}
    if profile.temperature:
        request["temperature"] = temperature
    if profile.extra_body:
        request["extra_body"] = dict(profile.extra_body)

    return request


def call_llm(system: str, user: str, tier: str = "cheap",
             temperature: float = 0.0, json_mode: bool = False) -> str:
    """One text call to the configured provider.

    This function does the I/O around _build_request: it gets the client, reads
    the model names, picks the profile, sends, and unpacks. The profile is
    derived from the URL of the client that will send this request, so the
    rules applied always match the provider actually receiving it.
    """
    import settings
    client = _get_client()
    request = _build_request(
        profile=providers.profile_for(client.base_url),
        models=settings.load().llm_models,
        system=system, user=user, tier=tier,
        temperature=temperature, json_mode=json_mode,
    )
    resp = client.chat.completions.create(**request)
    return resp.choices[0].message.content


def call_structured(system: str, user: str, schema: Type[T],
                    tier: str = "cheap", retries: int = 2,
                    temperature: float = 0.0) -> T:
    """Call, parse JSON into `schema` (pydantic model), retry on failure.

    json_mode=True asks the provider to emit valid JSON (where its profile
    supports JSON mode; _build_request also adds a JSON instruction if the
    prompt lacks one).

    temperature defaults to 0 (deterministic parsing). The resume tailor passes
    a little warmth for prose; structure still holds because json_mode + this
    validation + retry catch malformed output regardless of sampling.
    """
    for attempt in range(retries + 1):
        raw = call_llm(system, user, tier=tier, temperature=temperature, json_mode=True)
        try:
            return schema.model_validate_json(_extract_json(raw))
        except Exception:
            if attempt == retries:
                raise
            time.sleep(1.5 ** attempt)   # exponential backoff


def _extract_json(text: str) -> str:
    """Strip markdown fences and grab the outermost {...} block."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.split("```")[1].removeprefix("json").strip()
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end != -1:
        text = text[start:end + 1]
    return text


def smoke_test() -> str:
    """One cheap round-trip proving the key + wiring work. Exposed as a function
    (not just a __main__ block) so the Setup pane's "Test key" button runs the
    exact same check — better to find a bad key here than three stages deep."""
    return call_llm("You are terse.", "Reply with the word OK.")


# --- the Settings pane's provider checks -------------------------------------

REJECTED_KEY_MESSAGE = ("The provider rejected this API key. Check you copied all "
                        "of it, and that it is a key for this provider.")

def describe_error(e: Exception, model: str | None = None) -> str:
    """Plain-English explanation of a failed provider call, for the Settings pane.

    Most specific first: APITimeoutError is a subclass of APIConnectionError,
    and every HTTP error is a subclass of APIStatusError, so the order of these
    checks is the order of specificity. The wording is a first draft, to be
    revised once friends have actually read it.
    """
    if isinstance(e, openai.AuthenticationError):
        return REJECTED_KEY_MESSAGE
    if isinstance(e, openai.PermissionDeniedError):
        return ("This key doesn't have access to that model or feature. Check your "
                "account's access level or billing with the provider.")
    if isinstance(e, openai.NotFoundError):
        if model:
            return (f"The provider has no model called '{model}' that this key can use. "
                    "Pick another model, or check the URL.")
        return "The provider couldn't find that address. Check the URL (many end in /v1)."
    if isinstance(e, openai.RateLimitError):
        return ("The provider is rate-limiting this key, or the account balance is empty. "
                "Wait a minute, or check your balance with the provider.")
    if isinstance(e, openai.APITimeoutError):
        return "The provider took too long to answer. Try again."
    if isinstance(e, openai.APIConnectionError):
        return "Couldn't reach the provider. Check your internet connection and the URL."
    if isinstance(e, openai.BadRequestError):
        return f"The provider refused the request: {e.message[:200]}"
    if isinstance(e, openai.APIStatusError):
        return f"The provider returned an error (HTTP {e.status_code}). Try again in a minute."
    return str(e)          # ProviderConfigError / no-provider messages are already plain English


def list_models() -> list[str]:
    """Model ids the configured key can use, sorted. Raises the provider's own
    errors; the API layer turns them into messages with describe_error."""
    return sorted(m.id for m in _get_client().models.list())


PROBE_TIMEOUT = 10.0   # seconds; someone is waiting on the Save button


def _probe_client(base_url: str, key: str) -> OpenAI:
    """A throwaway client for checking a key BEFORE it is saved. Never cached:
    the shared client must only ever hold the saved provider. No retries and a
    short timeout, because the SDK's defaults (2 retries, 10 minutes) would
    freeze the Save button whenever a provider is slow or unreachable."""
    return OpenAI(api_key=key, base_url=base_url,
                  timeout=PROBE_TIMEOUT, max_retries=0)


class KeyRefused(Exception):
    """The provider definitely refused a key. Its message is for the user."""


def check_key(base_url: str, key: str) -> bool:
    """Ask the provider whether it accepts this key, before it is saved.

    Where to ask and which answers mean "no" come from the provider's Profile
    (usually GET /models and 401/403; costs no tokens). Returns True if the key
    was accepted, False if the check couldn't run (no such endpoint, offline,
    provider error). Raises KeyRefused on a definite "no".

    Only a definite "no" may block a save. A 404 or a timeout says nothing about
    the key, and treating it as a failure would lock out every valid provider
    that simply doesn't have the endpoint.
    """
    profile = providers.profile_for(base_url)
    try:
        _probe_client(base_url, key).get(profile.key_check_path, cast_to=object)
        return True
    except openai.APIStatusError as e:
        if e.status_code in profile.refused_statuses:
            raise KeyRefused(REJECTED_KEY_MESSAGE) from e
        return False
    except openai.APIError:          # connection failures and timeouts
        return False


def test_tiers() -> dict:
    """Send one tiny call through EACH tier, separately.

    Checking only the cheap tier (as smoke_test does) would let a typo in the
    writing model pass the test and then fail halfway through tailoring a
    resume. Each tier reports on its own, so the pane can say exactly which
    model is wrong. Catches only the failures a provider call can produce: the
    openai SDK's errors, a broken config, and "no provider set up".
    """
    import settings
    models = settings.load().llm_models
    results = {}
    for tier, model in (("cheap", models.cheap), ("quality", models.quality)):
        try:
            reply = call_llm("You are terse.", "Reply with the word OK.", tier=tier)
            results[tier] = {"ok": True, "model": model, "reply": (reply or "").strip()[:80]}
        except (openai.APIError, settings.ProviderConfigError, RuntimeError) as e:
            results[tier] = {"ok": False, "model": model, "error": describe_error(e, model)}
    return {"ok": all(r["ok"] for r in results.values()), "tiers": results}


if __name__ == "__main__":
    print("cheap tier says:", smoke_test())
