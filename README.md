# Job Application Pipeline

A local, single-user app that turns your job-alert inbox into a tailored-resume
production line:

**Gmail alerts → extract every posting → score fit → draft a tailored resume →
fact-check it → you approve → download a `.docx`.**

Everything runs on your machine. Your inbox, database, resumes, and API keys
never leave it — none of that is in this repository (see [Privacy](#privacy)).

---

## Quick start (the Windows app)

If someone sent you `JobPipeline-win64.zip`, this is all you need. No Python,
no terminal.

1. **Before you start**, send the person who gave you the app the Gmail address
   you will use. Google only lets addresses they have added sign in.
2. **Unzip** the file anywhere (Desktop is fine) and open the `JobPipeline`
   folder.
3. **Double-click `JobPipeline.exe`.** Windows may say *"Windows protected your
   PC"* because the app isn't signed. Click **More info**, then **Run anyway**.
   Your browser opens on the setup screen.
4. **Follow the setup steps.** Four are required:
   - **AI provider:** the app uses an AI service to read and score jobs. The
     default is DeepSeek: create an account at
     [platform.deepseek.com](https://platform.deepseek.com), add a few dollars of
     credit, make a key under *API keys*, and paste it in. Then press
     **Save Models and Test**.
   - **Gmail:** press **Connect Gmail…** and sign in. Google warns that the app
     *"hasn't been verified"*. Click **Continue**: the app only asks to read
     mail, never to send or delete it. You will need to reconnect about once a
     week; a banner tells you when.
   - **Profile and fact bank:** upload your current resume to build the fact
     bank, check every line, and save. Replace the example profile with a few
     lines about you and what you want.
   - The last three steps (ideal job, fit criteria, email sources) are optional.
5. **Use the board.** Press **Run Pipeline** to pull the last few days of job
   alerts. Open a role to paste the full job description and press **Tailor
   Resume**. Ctrl-click or Shift-click roles to select several, then archive,
   delete or move them together. Archived roles stay under **Archived** until
   you restore or delete them.

**Closing it:** close the browser tab, or press **Quit…**. The app stops by
itself when no tab is open. Double-click the exe again to come back.

**Your data** (your roles, resumes, key and Gmail sign-in) is stored in
`%APPDATA%\JobPipeline` on your computer only. Deleting the app folder doesn't
remove it, and a newer version of the app picks it up again.

**If something goes wrong,** send the file `%APPDATA%\JobPipeline\logs\app.log`
to whoever gave you the app.

---

## What it does

- **Ingest** job-alert emails from Gmail (LinkedIn / SEEK / Indeed / Greenhouse).
- **Extract** *every* posting from an email — alert digests list many jobs — into
  validated records.
- **Fit-score** each role against your profile and your stated preferences
  (0–100 + rationale + missing keywords + a track). The weights, score bands, and
  track names are yours to set in Setup.
- **Tailor** a resume for a role using only facts from your fact bank (RAG-style),
  then **grounding-check** every claim against that fact bank — an unsupported
  claim (e.g. "fine-tuned" when you only "used" a model) is flagged and blocks
  approval.
- **Fit & render** the draft to a **one-page** `.docx` in a fixed house style
  (Calibri, navy headings), auto-tightened to fill exactly one page.
- **Track** it all in a local web app: a status board (drag between
  interested → applied → interviewing → offer → rejected), a table, a job detail
  view, manual role entry, uploading an existing resume, multi-select with bulk
  archive / delete / move, an Archived view with restore, auto-archiving of
  roles left in Rejected (20 days by default), and a "run ingest" button.
- **Configure** all of it from a **Setup** page in the browser — API key, your
  profile and fact bank (buildable from a resume you already have), what an ideal
  role looks like, how fit is scored, and which senders to scrape. No file
  editing, no restart.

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
- A **DeepSeek API key** (the default LLM provider — OpenAI-compatible, cheap).
  Swappable in `llm.py`.
- A **Google Cloud project** with the Gmail API enabled, for reading your alerts.

## Setup

```bash
git clone <your-fork-url>
cd job-application-pipeline

python -m venv job_pipe_env
# Windows:  job_pipe_env\Scripts\activate
# macOS/Linux:  source job_pipe_env/bin/activate
pip install -r requirements.txt

python run_app.py
```

On a fresh install the app opens a **setup wizard** rather than the board: it
walks through the four things it cannot work without — an API key, Gmail, a
profile and a fact bank — and only then unlocks the board. Everything is done in
the browser, under **Settings** in the top nav afterwards; nothing needs a file
editor or a restart.

> Already had it configured before the wizard existed? You will never see it —
> an install with all four already in place is marked complete on first boot.

### 1. API key
Paste your [DeepSeek key](https://platform.deepseek.com/api_keys) into the
**API key** pane and press **Test key** to confirm it works before spending a
real run finding out it doesn't. It's written to `.env`, which is gitignored. A
real `DEEPSEEK_API_KEY` environment variable still takes priority.

### 2. Your profile and fact bank (required)
Under **Profile & fact bank**:
- **Profile** — a short summary of you. This is what fit scoring judges roles against.
- **Fact bank** — the *only* source the resume writer may draw on. **Upload a
  `.docx`/`.pdf` resume** and it's turned into a fact bank for you; it's shown in
  the editor **for review** and saved only when you press Save. Anything the
  resume was vague about comes back marked `(verify)`.

Both start as a demo persona, and the pane says so until you replace them — a fit
score against someone else's CV looks completely normal while meaning nothing.
Keep the fact bank truthful and specific: the grounding check rejects any resume
claim that isn't in it.

*(Prefer the terminal? `cp data/profile.example.md data/profile.md` and
`cp data/fact_bank.example.md data/fact_bank.md` still work — the Setup pane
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

Tokens for an app in Google's "Testing" mode expire after about 7 days. When that
happens the board keeps working and a **Reconnect Gmail** banner appears — you are
never sent back through setup.

Supplying your own Google client (only needed if you are not using a build that
bundles one):
1. In the [Google Cloud Console](https://console.cloud.google.com/): create a
   project and enable the **Gmail API**.
2. **OAuth consent screen** → External, publishing status **Testing**. Add the
   scope `.../auth/gmail.readonly`, and add every person who will use the app
   (including yourself) under **Test users**. Google blocks anyone not listed.
3. **Credentials → Create credentials → OAuth client ID → Web application.**
   Under *Authorised redirect URIs* add exactly:
   `http://127.0.0.1:8000/api/auth/google/callback`
   Web application, not Desktop app: a Desktop client's redirect URI is fixed at
   `http://localhost` and cannot be edited, so it cannot be pointed at this app's
   callback path. Google exempts `localhost`/`127.0.0.1` from its HTTPS rule, so
   a plain `http://` loopback URI is accepted here.
4. Download it as **`credentials.json`** into the project root. It is gitignored,
   and `jobpipe.spec` bundles it into the .exe.

The old terminal sign-in (`python -m pipeline` with no `token.json`) uses a
random loopback port and therefore still wants a **Desktop** client. Once
`token.json` exists — from either route — the CLI works with the web client too.

## Usage

### Run the pipeline (fetch + score)
```bash
python -m pipeline        # last 7 days
python -m pipeline 3      # last 3 days
```
Ingests your alerts, extracts all postings, and fit-scores any **new** ones
(already-scored jobs are skipped, so re-runs are fast and cheap).

### Run the web app
```bash
python run_app.py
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
pip install -r requirements-dev.txt
python build_exe.py
```
Produces `dist/JobPipeline/JobPipeline.exe` and `JobPipeline-win64.zip`. The
recipient unzips it and double-clicks — no Python, no terminal, no console
window. Their data lives in `%APPDATA%\JobPipeline`, so it survives replacing
the app folder with a newer build.

Two things to know before sending it:
- Whoever's `credentials.json` is bundled owns the Google project, and **every
  user's Gmail address must be added as a Test user** on its OAuth consent
  screen, or Google blocks their sign-in.
- The .exe is unsigned, so Windows SmartScreen shows "unknown publisher" on
  first launch (**More info → Run anyway**).

Set `JOBPIPE_DATA_DIR` to override where data is stored; it wins over both the
packaged and the dev location, which makes a throwaway profile easy to test.

### Tests
```bash
pip install -r requirements-dev.txt
python -m pytest -q       # offline; LLM calls are mocked
```

## Project structure

| Path | Role |
|------|------|
| `schemas.py` | Pydantic contracts for every LLM output |
| `llm.py` | One inference wrapper: model tiers, retries, JSON repair |
| `db.py` | SQLite: jobs / resumes, dedup, migrations |
| `stages/ingest.py` | Gmail → cleaned email bodies; inbox sender discovery |
| `stages/extract.py` | email → list of `Job`s (digests → many) |
| `stages/fitscore.py` | Job + profile → fit score; builds the rubric from settings |
| `stages/tailor.py` | Job + fact bank → draft + grounding check + one-page fit |
| `stages/render.py` | `ResumeDraft` → styled one-page `.docx` (deterministic) |
| `stages/fillcheck.py` | One-page fit: estimate height, tighten/trim to one page |
| `stages/factbank.py` | Uploaded resume → fact-bank markdown (for your review) |
| `settings.py` | Runtime config: API key (`.env`) + `data/settings.json` + the setup gate |
| `google_auth.py` | Gmail sign-in in the browser (OAuth authorization-code flow) |
| `paths.py` | Every path, split into code (`APP_DIR`) vs user data (`DATA_DIR`) |
| `lifecycle.py` | When the windowless app is allowed to stop itself |
| `pipeline.py` | Orchestrator — one command |
| `api.py` | FastAPI: JSON API + serves the frontend |
| `frontend/` | The web UI: board, Settings, first-run wizard (no build step) |
| `run_app.py` | Launcher: single instance, windowless-safe, opens your browser |
| `jobpipe.spec` / `build_exe.py` | PyInstaller recipe and the build script |
| `seed.py` | Boot helper: copies the example profile/fact bank in on a fresh install |
| `data/*.example.md` | Templates for your profile + fact bank |

## Privacy

Nothing personal is tracked by git — not now and not in history. `.gitignore`
excludes `applications.db` (+ backups), `token.json`, `credentials.json`, `.env`,
your `data/profile.md` and `data/fact_bank.md`, and `data/resumes/`. A clone
contains only code and the example templates.

In a packaged build none of that sits next to the app at all: it lives in
`%APPDATA%\JobPipeline`, which is per-Windows-user and survives replacing the
app folder.

## Notes & limits

- **Local, single-user.** No auth, meant to run on your own machine at localhost.
- **Sender discovery** is in Setup → Email sources (it used to mean running
  `python -m stages.ingest audit` and reading the output by eye — that still
  works, and now prints a `JOB?` marker beside the likely ones).
- **Alert emails are teasers.** The full JD lives behind each posting's link;
  paste it into the job before tailoring (scraping is deliberately avoided to
  respect the job boards' terms).
- **Dedup** is by normalized `company + title`, since the same role appears across
  boards with different tracking URLs.
- **One-page fit** uses a dependency-free height estimator, so it runs anywhere.
  An *exact* page check (`python -m stages.fillcheck <docx>`) is optional and needs
  MS Word (`docx2pdf`) or LibreOffice installed.
- Tailoring makes two quality-tier LLM calls per resume; fit-scoring makes one
  cheap call per new job.
