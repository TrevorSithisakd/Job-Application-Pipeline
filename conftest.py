"""Pytest bootstrap. Runs before any test module is imported.

Two jobs:
  1. Put the project root on sys.path so tests can `import db`, `import schemas`,
     `from stages import tailor` regardless of how pytest is invoked.
  2. Set a dummy provider (LLM_API_KEY + LLM_BASE_URL). `import llm` does not need
     one (config is resolved lazily), so this is not load-bearing for imports. It
     is a TRIPWIRE. The tests monkeypatch every LLM call, so if a real call ever
     slips through, it fails instead of quietly spending money against whatever
     key happens to be in the developer's environment.

     The URL points at port 9 on loopback (the "discard" port, where nothing
     listens), so a leaked call is refused instantly by the OS and never leaves
     the machine. The old tripwire sent a bogus key to DeepSeek's real servers.
     That was safe, but it was still a network call.

The fixture below is for tests that need NO provider at all. Setting these vars
here means a test that only deletes one of them still sees the others, so a
"without a key" test has to clear all three.
"""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["LLM_API_KEY"] = "test-key-not-used"
os.environ["LLM_BASE_URL"] = "http://127.0.0.1:9/v1"

LLM_ENV_VARS = ("LLM_API_KEY", "LLM_BASE_URL", "DEEPSEEK_API_KEY")


@pytest.fixture
def no_llm_env(monkeypatch):
    """Remove every provider env var: the new pair and the legacy DeepSeek key."""
    for name in LLM_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
