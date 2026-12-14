"""Every file path in the project resolves from here — never from the cwd.

Why this exists: `Path("data/profile.md")` is relative to wherever you launched
python from, not to the code. Run the pipeline from another directory and those
reads silently return nothing instead of raising, so a fit score gets computed
against a BLANK profile and looks perfectly normal. Anchoring to __file__ makes
the location independent of how you invoke it.

Two anchors, not one. Once this ships as a PyInstaller .exe, "where the code
lives" and "where the data lives" stop being the same directory:

  APP_DIR  — read-only bundled resources: frontend/, data/*.example.md, a
             bundled credentials.json. In a frozen build PyInstaller unpacks
             these into a temp dir it reports as sys._MEIPASS and DELETES on
             exit. Writing your database there means losing it when the app
             closes — and often failing outright, since it may be read-only.
  DATA_DIR — everything the user creates or edits: the DB, .env, the OAuth
             token, profile/fact-bank, generated resumes. Frozen, that is
             %APPDATA%/JobPipeline. In a dev checkout it is the repo root, so
             the developer layout is exactly what it always was.

The frozen-vs-dev decision lives in `_resolve_data_dir`, a pure function that
takes sys.frozen and the env vars as ARGUMENTS. Only the two lines below it
read the real environment. That split is what makes the packaged behaviour
testable from an ordinary `pytest` run, where nothing is frozen.

LEARN: cwd vs module location; resource dir vs data dir; pushing
environment-dependent decisions into pure functions so they can be tested.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# Where the code/resources live. sys._MEIPASS only exists inside a PyInstaller
# bundle, hence the getattr rather than a plain attribute read.
APP_DIR = (
    Path(sys._MEIPASS)  # type: ignore[attr-defined]
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)

# Kept as an alias: existing imports (`from paths import ROOT`) mean "next to
# the code" — e.g. api.py mounting frontend/ — which is exactly APP_DIR.
ROOT = APP_DIR


def _resolve_data_dir(
    frozen: bool, env: str | None, appdata: str | None, repo_root: Path
) -> Path:
    """Decide where user data goes. Pure: no env reads, no filesystem access.

    Precedence, highest first:
      1. `env` (JOBPIPE_DATA_DIR) — the manual override: portable installs,
         tests, or a user who wants their data on another drive.
      2. `<appdata>/JobPipeline` when frozen — the Windows convention, and a
         directory the user is guaranteed to be able to write to.
      3. `repo_root` — the dev checkout, unchanged from before packaging.

    Empty strings count as unset. A blank env var is a real case (`set
    JOBPIPE_DATA_DIR=` leaves the key present with no value), and `Path("")`
    is `.` — the cwd, i.e. the exact silent-wrong-directory bug this module
    exists to prevent.

    Frozen with no APPDATA falls through to repo_root instead of raising: this
    runs at import, so an exception here kills the app before it can show the
    user an error. A wrong-but-present directory can at least be reported.
    """
    if env:
        return Path(env)
    if frozen and appdata:
        return Path(appdata) / "JobPipeline"
    return repo_root


DATA_DIR = _resolve_data_dir(
    frozen=getattr(sys, "frozen", False),
    env=os.environ.get("JOBPIPE_DATA_DIR"),
    appdata=os.environ.get("APPDATA"),
    repo_root=Path(__file__).resolve().parent,
)
# Created once, here, so no caller has to guard its first write. On a dev
# checkout this is a no-op; frozen, it is the first time the directory exists.
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "applications.db"
ENV_FILE = DATA_DIR / ".env"

# Google OAuth: token.json is written on first auth, so it must be writable.
TOKEN_FILE = DATA_DIR / "token.json"


def _resolve_credentials(data_dir: Path, app_dir: Path) -> Path:
    """A credentials.json the user dropped into their data dir wins over the
    bundled one — that is how they point the app at their own Google project
    without a rebuild. With neither present, name the bundled location so the
    caller's error message can point at one concrete path.
    """
    user_supplied = data_dir / "credentials.json"
    return user_supplied if user_supplied.exists() else app_dir / "credentials.json"


CREDENTIALS_FILE = _resolve_credentials(DATA_DIR, APP_DIR)

# Personal data (gitignored) — read as context by the fit-score and resume
# stages, and edited through the setup screen, so they live in DATA_DIR.
PROFILE_FILE = DATA_DIR / "data" / "profile.md"
FACT_BANK_FILE = DATA_DIR / "data" / "fact_bank.md"

# Generated resume drafts (gitignored): data/resumes/<job_id>/v<n>.json + .md
RESUMES_DIR = DATA_DIR / "data" / "resumes"
