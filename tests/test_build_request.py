"""The spec for llm._build_request. Make these pass.

_build_request is pure, so these tests need no network, no .env and no mocks:
they hand it a profile, the model names and a prompt, and inspect the dict it
returns. Each test is one rule from the function's docstring.

Run just this file:
    .\\job_pipe_env\\Scripts\\python.exe -m pytest tests/test_build_request.py -v

The last test checks the wiring around it (call_llm). That part is already
written, so it passes as soon as _build_request does.
"""
from __future__ import annotations

import json
from types import MappingProxyType

import pytest

from jobpipe import llm, providers
from jobpipe.providers import Profile
from jobpipe.schemas import LLMModels

MODELS = LLMModels(cheap="fast-model", quality="writing-model")
DEEPSEEK = providers.profile_for("https://api.deepseek.com")
OPENAI = providers.profile_for("https://api.openai.com/v1")
NO_JSON_MODE = Profile(json_object=False)            # e.g. a local server (Phase 2)
NO_TEMPERATURE = Profile(temperature=False)


def build(profile=OPENAI, system="You extract jobs.", user="Email body",
          tier="cheap", temperature=0.0, json_mode=False):
    return llm._build_request(profile=profile, models=MODELS, system=system,
                              user=user, tier=tier, temperature=temperature,
                              json_mode=json_mode)


# --- rule 1: tier -> model ---------------------------------------------------

def test_cheap_tier_uses_the_fast_model():
    assert build(tier="cheap")["model"] == "fast-model"


def test_quality_tier_uses_the_writing_model():
    assert build(tier="quality")["model"] == "writing-model"


def test_unknown_tier_fails_loudly():
    """A typo like tier="qualty" must not silently use the cheap model."""
    with pytest.raises(ValueError):
        build(tier="qualty")


# --- rule 2: messages --------------------------------------------------------

def test_messages_are_system_then_user():
    msgs = build(system="SYS", user="USR")["messages"]
    assert [m["role"] for m in msgs] == ["system", "user"]
    assert msgs[1]["content"] == "USR"


# --- rule 3: the JSON instruction --------------------------------------------

def test_json_instruction_added_when_the_prompt_never_says_json():
    system = build(system="Extract the jobs.", user="Email", json_mode=True)["messages"][0]["content"]
    assert system == "Extract the jobs.\n\n" + llm.JSON_INSTRUCTION


@pytest.mark.parametrize("system, user", [
    ("Return JSON with a jobs list.", "Email"),    # system mentions it
    ("Extract the jobs.", "Reply in json please"),  # user mentions it, lower case
])
def test_json_instruction_not_added_when_already_mentioned(system, user):
    assert build(system=system, user=user, json_mode=True)["messages"][0]["content"] == system


def test_json_instruction_not_added_without_json_mode():
    assert build(system="Write prose.", json_mode=False)["messages"][0]["content"] == "Write prose."


def test_json_instruction_still_added_when_the_provider_has_no_json_mode():
    """No response_format to lean on, so the prompt is the only way to ask."""
    system = build(profile=NO_JSON_MODE, system="Extract.", json_mode=True)["messages"][0]["content"]
    assert system.endswith(llm.JSON_INSTRUCTION)


# --- rule 4: response_format -------------------------------------------------

def test_json_mode_sets_response_format_when_the_provider_supports_it():
    assert build(json_mode=True)["response_format"] == {"type": "json_object"}


def test_no_response_format_without_json_mode():
    assert "response_format" not in build(json_mode=False)


def test_no_response_format_when_the_provider_lacks_json_mode():
    assert "response_format" not in build(profile=NO_JSON_MODE, json_mode=True)


# --- rule 5: temperature -----------------------------------------------------

def test_temperature_is_sent_when_the_provider_accepts_it():
    assert build(temperature=0.3)["temperature"] == 0.3


def test_temperature_is_left_out_when_the_provider_rejects_it():
    assert "temperature" not in build(profile=NO_TEMPERATURE, temperature=0.3)


# --- rule 6: extra_body ------------------------------------------------------

def test_deepseek_gets_its_thinking_switch():
    assert build(profile=DEEPSEEK)["extra_body"] == {"thinking": {"type": "disabled"}}


def test_other_providers_get_no_extra_body():
    assert "extra_body" not in build(profile=OPENAI)


def test_request_is_json_serialisable():
    """The request goes over the wire as JSON. The profile stores extra_body as
    a read-only MappingProxyType, which json.dumps cannot handle."""
    json.dumps(build(profile=DEEPSEEK, json_mode=True))


# --- purity ------------------------------------------------------------------

def test_same_inputs_same_output_and_the_profile_is_untouched():
    before = dict(DEEPSEEK.extra_body)
    assert build(profile=DEEPSEEK, json_mode=True) == build(profile=DEEPSEEK, json_mode=True)
    assert dict(DEEPSEEK.extra_body) == before
    assert isinstance(DEEPSEEK.extra_body, MappingProxyType)


# --- the wiring around it (already written) ----------------------------------

class FakeClient:
    """Stands in for the OpenAI client: records the request, returns a canned reply."""
    base_url = "https://api.deepseek.com/"

    def __init__(self):
        self.sent = None
        self.chat = self
        self.completions = self

    def create(self, **request):
        self.sent = request
        message = type("M", (), {"content": "ok"})
        choice = type("C", (), {"message": message})
        return type("R", (), {"choices": [choice]})


def test_call_llm_sends_what_build_request_returns(monkeypatch):
    fake = FakeClient()
    monkeypatch.setattr(llm, "_get_client", lambda: fake)
    monkeypatch.setattr("jobpipe.settings.load", lambda: type("S", (), {"llm_models": MODELS}))

    assert llm.call_llm("Extract.", "Email", tier="quality", json_mode=True) == "ok"
    assert fake.sent["model"] == "writing-model"
    assert fake.sent["extra_body"] == {"thinking": {"type": "disabled"}}   # chosen from the client's URL
