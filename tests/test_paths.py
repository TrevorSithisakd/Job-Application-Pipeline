"""Tests for the resource-dir / data-dir split in `paths.py`.

Why these are pure-function tests: the interesting behaviour only happens inside
a PyInstaller bundle, where `sys.frozen` is set and the code lives in a
read-only temp dir. We cannot recreate that from a test run, and faking it by
monkeypatching `sys.frozen` would test our fake rather than the decision.
So the decision itself lives in `_resolve_data_dir(frozen, env, appdata, root)`,
which takes the environment as arguments and never touches the filesystem —
every frozen/dev combination becomes an ordinary table of inputs.

LEARN: push environment-dependent decisions into pure functions; keep the
impure part (reading sys/os.environ, mkdir) to a single line at import time.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

import paths


# --- _resolve_data_dir: precedence ------------------------------------------

def test_env_var_beats_frozen_and_appdata(tmp_path):
    """An explicit JOBPIPE_DATA_DIR is the escape hatch — it wins over everything."""
    env_dir = tmp_path / "chosen"
    appdata = tmp_path / "AppData" / "Roaming"

    result = paths._resolve_data_dir(
        frozen=True, env=str(env_dir), appdata=str(appdata), repo_root=tmp_path / "repo"
    )

    assert result == env_dir


def test_frozen_with_appdata_uses_appdata_jobpipeline(tmp_path):
    """The packaged case: write beside the user's other app data, not into the bundle."""
    appdata = tmp_path / "AppData" / "Roaming"

    result = paths._resolve_data_dir(
        frozen=True, env=None, appdata=str(appdata), repo_root=tmp_path / "repo"
    )

    assert result == appdata / "JobPipeline"


def test_not_frozen_uses_repo_root(tmp_path):
    """The dev case must be unchanged: data stays in the checkout."""
    repo_root = tmp_path / "repo"

    result = paths._resolve_data_dir(
        frozen=False, env=None, appdata=str(tmp_path / "AppData"), repo_root=repo_root
    )

    assert result == repo_root


def test_empty_env_var_is_treated_as_unset(tmp_path):
    """`set JOBPIPE_DATA_DIR=` leaves an empty string, not an absent key. Empty
    must not resolve to Path("") — that is the cwd, the bug this module exists to avoid."""
    appdata = tmp_path / "AppData"

    result = paths._resolve_data_dir(
        frozen=True, env="", appdata=str(appdata), repo_root=tmp_path / "repo"
    )

    assert result == appdata / "JobPipeline"


def test_frozen_without_appdata_falls_back_to_repo_root(tmp_path):
    """No APPDATA (non-Windows, stripped env) must degrade, not raise: a missing
    env var at import time would otherwise take the whole app down before startup."""
    repo_root = tmp_path / "repo"

    result = paths._resolve_data_dir(
        frozen=True, env=None, appdata=None, repo_root=repo_root
    )

    assert result == repo_root


def test_empty_appdata_is_treated_as_unset(tmp_path):
    repo_root = tmp_path / "repo"

    result = paths._resolve_data_dir(
        frozen=True, env=None, appdata="", repo_root=repo_root
    )

    assert result == repo_root


# --- _resolve_credentials ----------------------------------------------------

def test_credentials_prefers_the_user_supplied_copy(tmp_path):
    """A credentials.json the user dropped into their data dir beats the bundled
    one — that is how they point the app at their own Google project."""
    data_dir = tmp_path / "data_dir"
    app_dir = tmp_path / "app_dir"
    data_dir.mkdir()
    app_dir.mkdir()
    (data_dir / "credentials.json").write_text("{}", encoding="utf-8")
    (app_dir / "credentials.json").write_text("{}", encoding="utf-8")

    assert paths._resolve_credentials(data_dir, app_dir) == data_dir / "credentials.json"


def test_credentials_falls_back_to_the_bundled_copy(tmp_path):
    data_dir = tmp_path / "data_dir"
    app_dir = tmp_path / "app_dir"
    data_dir.mkdir()
    app_dir.mkdir()
    (app_dir / "credentials.json").write_text("{}", encoding="utf-8")

    assert paths._resolve_credentials(data_dir, app_dir) == app_dir / "credentials.json"


def test_credentials_points_at_the_app_dir_when_nothing_exists(tmp_path):
    """Neither file present: return the bundled location so the caller's error
    message names one concrete path instead of None."""
    data_dir = tmp_path / "data_dir"
    app_dir = tmp_path / "app_dir"
    data_dir.mkdir()
    app_dir.mkdir()

    assert paths._resolve_credentials(data_dir, app_dir) == app_dir / "credentials.json"


# --- module-level wiring -----------------------------------------------------

def test_root_is_an_alias_of_app_dir():
    """Existing code does `from paths import ROOT` to find frontend/; it must
    keep meaning "where the code lives", not "where the data lives"."""
    assert paths.ROOT == paths.APP_DIR


def test_user_data_paths_live_under_data_dir():
    data_dir = paths.DATA_DIR
    assert paths.DB_PATH == data_dir / "applications.db"
    assert paths.ENV_FILE == data_dir / ".env"
    assert paths.TOKEN_FILE == data_dir / "token.json"
    assert paths.PROFILE_FILE == data_dir / "data" / "profile.md"
    assert paths.FACT_BANK_FILE == data_dir / "data" / "fact_bank.md"
    assert paths.RESUMES_DIR == data_dir / "data" / "resumes"


def test_data_dir_exists_after_import():
    """Import creates it, so no caller has to guard its first write."""
    assert paths.DATA_DIR.is_dir()


@pytest.mark.skipif(
    getattr(sys, "frozen", False) or bool(os.environ.get("JOBPIPE_DATA_DIR")),
    reason="only meaningful for a plain dev checkout with no override",
)
def test_dev_run_keeps_data_in_the_checkout():
    """Guard against the frozen branch leaking into the dev setup."""
    assert paths.DATA_DIR == Path(paths.__file__).resolve().parent
