# Development

How the app works, and how to run, test and build it from source. For using
the app, see the [README](../README.md).

## How it works

```
Gmail alerts ─▶ ingest ─▶ extract (LLM, one email → many Jobs) ─▶ SQLite(jobs)
                                                │
                                       fit-score (LLM) ─▶ SQLite(fit + track)
                                                │
   fact bank + JD ─▶ tailor (LLM) ─▶ grounding (LLM) ─▶ one-page fit ─▶ render ─▶ SQLite(resumes) + .docx
                                                │
                                    FastAPI + web UI (localhost)
```

Two ideas hold it together:
1. **Every stage boundary is a typed contract** (a Pydantic schema). If an LLM's
   output doesn't validate, it's rejected and retried.
2. **The probabilistic surface is kept small.** LLMs draft and fact-check;
   plain Python renders the `.docx` and enforces structure — so the output is
   reproducible and testable.

## Requirements

- **Python 3.10+**
- An **API key** for any OpenAI-compatible AI provider (DeepSeek is the default
  and cheapest; OpenAI, Google Gemini and OpenRouter are built in). Chosen in
  Settings, not in code.
- A **Google Cloud project** with the Gmail API enabled, for reading your alerts.

## Setup

```bash
git clone https://github.com/TrevorSithisakd/Job-Application-Pipeline.git
cd Job-Application-Pipeline

python -m venv job_pipe_env
# Windows:  job_pipe_env\Scripts\activate
# macOS/Linux:  source job_pipe_env/bin/activate
pip install -e ".[dev]"

python -m jobpipe
```

On a fresh install the app opens a **setup wizard** rather than the board: it
walks through what it cannot work without — an API key, Gmail, a profile, a fact
bank, and the name for the top of your resumes — and only then unlocks the board. Everything is done in
the browser, under **Settings** in the top nav afterwards; nothing needs a file
editor or a restart.

> Already had it configured before the wizard existed? You will never see it —
> an install with everything already in place is marked complete on first boot.
> An install set up before the resume header existed gets a banner asking for it.

### 1. AI provider
Under **AI provider**, pick a provider (DeepSeek is the default), paste its API
key and press **Save Models and Test** to confirm both models answer before
spending a real run finding out they don't. The key is written to `.env`, which
is gitignored. A real `LLM_API_KEY` + `LLM_BASE_URL` pair in the environment
still takes priority.

### 2. Your profile and fact bank (required)
Under **Profile & fact bank**:
- **Resume header** — your name and contact line, printed at the top of every
  tailored resume exactly as you type them. Uploading a resume fills them in for
  you to check; tailoring refuses to start until a name is saved.
- **Profile** — a short summary of you. This is what fit scoring judges roles against.
- **Fact bank** — the *only* source the resume writer may draw on. **Upload a
  `.docx`/`.pdf` resume** and it's turned into a fact bank for you; it's shown in
  the editor **for review** and saved only when you press Save. Anything the
  resume was vague about comes back marked `(verify)`.

Both start as a demo persona, and the pane says so until you replace them — a fit
score against someone else's CV looks completely normal while meaning nothing.
Keep the fact bank truthful and specific: the grounding check rejects any resume
claim that isn't in it.

*(Prefer the terminal? `cp jobpipe/data/profile.example.md data/profile.md` and
`cp jobpipe/data/fact_bank.example.md data/fact_bank.md` still work — the Setup pane
reads and writes those same two files.)*

### 3. What an ideal job looks like, and how fit is judged
- **Ideal job** — target titles, locations, remote policy, seniority, salary
  floor, must-haves, nice-to-haves, dealbreakers, and your own track names.
- **Fit criteria** — a weight per scoring dimension, the score bands (what 80+
  *means*), and a free-text box for anything else. **Preview the prompt** shows
  the exact text your sliders generate, and **Rescore the board** re-applies
  changed criteria to roles already scored.

### 4. Which emails to scrape
Under **Email sources**, **Scan inbox** sweeps your Updates tab and lists every
sender it finds, with the job boards already ticked and a sample subject line
under each as evidence. Tick what you want, add anything it missed by hand, and
Save. Until you do, ingest falls back to the built-in job-board list, so it
behaves exactly as it did before.

The scan needs Gmail authorised first (step 5).

### 5. Gmail access
Press **Connect Gmail** in the wizard (or under **Settings → Gmail**). It sends
you to Google's own sign-in page for **read-only** Gmail access and returns to
the app, which stores the token in `token.json`. No terminal, and this app never
sees your password.

If Google revokes access (a password change, or every 7 days while the Google
project is in Testing mode), the board keeps working and a **Reconnect Gmail**
banner appears — you are never sent back through setup.

To use your own Google client instead of the bundled one, see
[Google setup](GOOGLE_SETUP.md).

Signing in only happens in the app. Connect Gmail there once and the
`python -m jobpipe.pipeline` command line reuses the same `token.json`.

## Usage

### Run the pipeline (fetch + score)
```bash
python -m jobpipe.pipeline        # last 7 days
python -m jobpipe.pipeline 3      # last 3 days
```
Ingests your alerts, extracts all postings, and fit-scores any **new** ones
(already-scored jobs are skipped, so re-runs are fast and cheap).

### Run the web app
```bash
python -m jobpipe
```
Opens `http://127.0.0.1:8000`. Ctrl+C stops it, or press **Quit** in the nav.
(In a dev run the server keeps going when you close the tab. The packaged app
exits instead — see below.) From there you can:
- browse the **board / table**, filter, and drag jobs between statuses;
- open a role, **paste the full JD** (alerts only carry a teaser), then **Tailor**;
- review the resume **preview** and the **grounding** report, **Approve**, and
  **Download .docx**;
- **Upload** an existing `.docx`/`.pdf` resume to a role (kept as an "uploaded" version);
- **Add a role manually**, **archive** a role (× on any card/row, with Undo),
  select several (Ctrl/Cmd-click, Shift-click, or *Select All* on a column) to
  **archive, delete or move them together**, or **run ingest** for a chosen
  window right from the toolbar;
- open **Settings** to change your key, Gmail connection, profile, fact bank,
  ideal-job preferences, scoring criteria, or email sources — all without restarting.

### Build the Windows app (to give to someone else)
```bash
python scripts/build_exe.py
```
Produces `dist/JobPipeline/JobPipeline.exe` and `JobPipeline-win64.zip`. The
recipient unzips it and double-clicks — no Python, no terminal, no console
window. Their data lives in `%APPDATA%\JobPipeline`, so it survives replacing
the app folder with a newer build.

Two things to know before sending it:
- Whoever's `credentials.json` is bundled owns the Google project. While it is
  in **Testing**, add every user's Gmail address as a Test user (up to 100)
  before they connect, and expect them to reconnect weekly. Publishing it
  removes both (see [Google setup](GOOGLE_SETUP.md)).
- The .exe is unsigned, so Windows SmartScreen shows "unknown publisher" on
  first launch (**More info → Run anyway**).

Set `JOBPIPE_DATA_DIR` to override where data is stored; it wins over both the
packaged and the dev location, which makes a throwaway profile easy to test.

### Publish a release
Releases are built by GitHub, not on your PC. Bump `__version__` in
`jobpipe/__init__.py`, add the version to `CHANGELOG.md`, merge, then tag the
merged commit with the same version:

```bash
git checkout main
git pull
git tag v0.1.0-alpha
git push origin v0.1.0-alpha
```

The **Release** workflow runs the tests on Windows, builds the app, and
publishes `JobPipeline-win64.zip` on the
[Releases page](https://github.com/TrevorSithisakd/Job-Application-Pipeline/releases)
with that version's CHANGELOG section as its notes. It refuses a tag that
doesn't match `__version__`. A version with a suffix (`-alpha`, `-beta`, `-rc1`)
is published as a **pre-release**. The bundled Google client comes from the
`GOOGLE_CREDENTIALS_JSON` repository secret (the whole `credentials.json`);
without it the build still works, but Connect Gmail can't sign in.

### Tests
```bash
python -m pytest -q       # offline; LLM calls are mocked
```

After `python scripts/build_exe.py`, test the packaged app itself:
```bash
python scripts/smoke_exe.py          # offline: launch, first-run state, bulk actions, auto-exit
python scripts/smoke_exe.py --live   # also fit-scores and tailors one real resume (a few cents)
```
Quit Job Pipeline first: the smoke test needs port 8000. `--live` copies your key,
Gmail token, profile and fact bank into a temp folder and deletes it afterwards.

## Project structure

| Path | Role |
|------|------|
| `jobpipe/schemas.py` | Pydantic contracts for every LLM output and the settings |
| `jobpipe/llm.py` | One inference wrapper: model tiers, retries, JSON repair |
| `jobpipe/providers.py` | What each AI provider accepts, and the Settings presets |
| `jobpipe/db.py` | SQLite: jobs / resumes / processed emails, dedup, archive, migrations |
| `jobpipe/stages/ingest.py` | Gmail → cleaned email bodies; inbox sender discovery |
| `jobpipe/stages/extract.py` | email → list of `Job`s (digests → many) |
| `jobpipe/stages/fitscore.py` | Job + profile → fit score; builds the rubric from settings |
| `jobpipe/stages/tailor.py` | Job + fact bank → draft + grounding check + one-page fit |
| `jobpipe/stages/render.py` | `ResumeDraft` → styled one-page `.docx` (deterministic) |
| `jobpipe/stages/fillcheck.py` | One-page fit: estimate height, tighten/trim to one page |
| `jobpipe/stages/factbank.py` | Uploaded resume → fact-bank markdown (for your review) |
| `jobpipe/settings.py` | Runtime config: API key (`.env`) + `data/settings.json` + the setup gate |
| `jobpipe/google_auth.py` | Gmail sign-in in the browser (OAuth authorization-code flow) |
| `jobpipe/paths.py` | Every path, split into code (`APP_DIR`) vs user data (`DATA_DIR`) |
| `jobpipe/lifecycle.py` | When the windowless app is allowed to stop itself |
| `jobpipe/pipeline.py` | Orchestrator: ingest, extract and score in one command |
| `jobpipe/api.py` | FastAPI: JSON API + serves the frontend |
| `jobpipe/frontend/` | The web UI: board, Settings, first-run wizard (no build step) |
| `jobpipe/launcher.py` | Launcher: single instance, windowless-safe, opens your browser |
| `jobpipe/seed.py` | Boot helper: copies the example profile/fact bank in on a fresh install |
| `jobpipe/data/*.example.md` | Templates for your profile + fact bank |
| `jobpipe/__init__.py` | The version number |
| `scripts/jobpipe.spec`, `scripts/build_exe.py` | PyInstaller recipe and the build script |
| `scripts/smoke_exe.py` | Tests the built exe in a clean environment (`--live` also tailors a real resume) |
| `.github/workflows/` | CI on every push and pull request; release builds on version tags |
| `scripts/release_notes.py` | Prints a version's CHANGELOG section as the release notes |
| `tests/` | The test suite (offline; LLM calls are mocked) |

## Notes & limits

- **Local, single-user.** No auth, meant to run on your own machine at localhost.
- **Sender discovery** is in Setup → Email sources.
- **Alert emails are teasers.** The full JD lives behind each posting's link;
  paste it into the job before tailoring (scraping is deliberately avoided to
  respect the job boards' terms).
- **Dedup** is by normalized `company + title`, since the same role appears across
  boards with different tracking URLs.
- **Delete vs archive.** A deleted role can come back: job boards repeat a posting
  in later alert emails, and a new email isn't one the app has seen. Archive keeps
  the role's record, so a repeat stays archived. Use archive for "never show me
  this again" and delete for "drop the data".
- **Gmail access** lasts until Google revokes it (or 7 days while the Google
  project is in Testing mode); a banner asks you to reconnect, and the board
  keeps working meanwhile.
- **Unverified Google app.** Until the Google project is verified, users see a
  warning when connecting Gmail. In Testing only listed test users (up to 100)
  can sign in; once published, at most 100 people ever can.
- **One-page fit** uses a dependency-free height estimator, so it runs anywhere.
- Tailoring makes two quality-tier LLM calls per resume; fit-scoring makes one
  cheap call per new job.
