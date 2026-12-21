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

1. **Unzip** the file anywhere (Desktop is fine) and open the `JobPipeline`
   folder.
2. **Double-click `JobPipeline.exe`.** Windows may say *"Windows protected your
   PC"* because the app isn't signed. Click **More info**, then **Run anyway**.
   Your browser opens on the setup screen.
3. **Follow the setup steps.** Four are required:
   - **AI provider:** the app uses an AI service to read and score jobs. The
     default is DeepSeek: create an account at
     [platform.deepseek.com](https://platform.deepseek.com), add a few dollars of
     credit, make a key under *API keys*, and paste it in. Then press
     **Save Models and Test**.
   - **Gmail:** press **Connect Gmail…** and sign in. Google warns *"Google
     hasn't verified this app"*. Click **Advanced**, then **Go to Job
     Pipeline**: the app only asks to read mail, never to send or delete it. If
     Google ever asks you to sign in again, a banner tells you.
   - **Profile and fact bank:** upload your current resume to build the fact
     bank, check every line, and save. Check the name and contact line it fills
     in for the top of your resumes and press **Save Header**. Replace the
     example profile with a few lines about you and what you want.
   - The last three steps (ideal job, fit criteria, email sources) are optional.
4. **Use the board.** Press **Run Pipeline** to pull the last few days of job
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

## Features (v1)

**Finding roles**
- **Ingest** job-alert emails from Gmail (LinkedIn, SEEK, Indeed, Greenhouse, or any
  sender you add) for a 1–7 day window, with a read-only Gmail permission.
- **Sender discovery:** scan your inbox to find which senders are job alerts and
  choose which ones to read.
- **Extract** *every* posting from an email (alert digests list many jobs) into
  validated records, de-duplicated by company and title across job boards.
- **Cheap re-runs:** emails already handled are skipped before any AI call, and
  roles already scored are not scored again. Gmail rate limits are retried
  instead of aborting the run.
- **Add a role by hand** for anything you found outside your inbox.

**Judging fit**
- **Fit-score** each role from 0 to 100 against your profile and preferences,
  with a rationale, missing keywords and a track.
- **Your criteria:** ideal titles, locations, seniority, salary floor, skills and
  dealbreakers, plus the scoring weights, score bands and extra instructions.
  Preview the exact prompt, and rescore the board after changing them.

**Writing resumes**
- **Tailor** a resume for a role using only facts from your fact bank, then
  **grounding-check** every claim against it. An unsupported claim is flagged and
  blocks approval.
- **Fit and render** the draft to a **one-page** `.docx` in a fixed house style.
- **Build the fact bank** from a resume you already have (.docx or .pdf); vague
  lines come back marked for you to verify.
- Keep every version, preview it, see the grounding report, approve it, and
  download the `.docx`. You can also attach a resume you wrote yourself.

**Managing the board**
- A **status board** (interested → applied → interviewing → offer → rejected)
  with drag and drop, and a sortable, filterable **table**.
- **Multi-select:** Ctrl/Cmd-click, Shift-click for a range, Space on a focused
  card, or *Select All* on a column. A selection bar moves, archives or deletes
  them together, with Undo for moves and archives.
- **Archive** instead of delete: archived roles leave the board but stay out of
  future ingests too, and live in an **Archived** view where you can restore
  them or delete them permanently.
- **Auto-archive** roles that have sat in Rejected for 20 days (adjustable in
  Settings → Archiving, 0 turns it off).

**Running it**
- **Any OpenAI-compatible AI provider:** DeepSeek, OpenAI, Google Gemini,
  OpenRouter, or a custom URL, with separate fast and writing models and a
  built-in test.
- A **first-run setup wizard** that won't open the board until the AI provider,
  Gmail, profile and fact bank are in place, then a **Settings** page for all of it.
  No file editing, no restart.
- A **Windows app** (`JobPipeline.exe`): no Python, no console window. It opens
  your browser, keeps your data in `%APPDATA%\JobPipeline`, and stops by itself
  when the last tab closes.

## What's next

**v1 release (in progress).** Everything above is built and passes the
automated release checks, including a smoke test of the packaged exe with a real
tailored resume. What's left is hands-on: a Gmail sign-in on a fresh install and
a first run on a friend's PC.

**v1.1**
- **Claude (Anthropic) as a provider.** Anthropic's OpenAI-compatible endpoint
  doesn't support everything this app needs, so it gets its own adapter.
- **A "verified" provider check in the wizard:** *Next* only unlocks after both
  models pass the test.
- **Cited facts in every resume claim.** Each fact-bank line gets a stable ID, and
  the writer must cite the IDs behind every bullet. Code rejects a citation to a
  fact that doesn't exist, and the fact-checker compares each claim with only the
  facts it cites instead of the whole fact bank. That is stricter and uses fewer
  tokens.
- **Resume rules enforced in code, not just asked for.** Rules that are only in
  the prompt today ("3–5 projects", "profile is 3–4 lines", "no em dashes") move
  into the resume schema, which rejects or normalises a draft that breaks them.
- **Schema-constrained output** on providers that support it (OpenAI's strict
  structured outputs, Gemini's response schema). The draft is then always valid,
  so a malformed reply no longer costs a full retry. Providers without it keep
  today's JSON mode with validation, and a retry passes the validation error back
  to the model.
- An app icon.

**Phase 2: a local model (research)**
- Can a small, free-to-download model running on your own GPU match a cloud
  model at grounded resume tailoring? The plan is to distil one from the cloud
  model's output, train it locally on synthetic and real applications, and
  measure it against an evaluation set.
- If it holds up, it ships as a **bring-your-own local model** option (Ollama,
  LM Studio and similar), so the app can run with no API key and nothing leaving
  your machine.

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
git clone <your-fork-url>
cd job-application-pipeline

python -m venv job_pipe_env
# Windows:  job_pipe_env\Scripts\activate
# macOS/Linux:  source job_pipe_env/bin/activate
pip install -r requirements.txt

python run_app.py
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

If Google revokes access (a password change, or every 7 days while the Google
project is in Testing mode), the board keeps working and a **Reconnect Gmail**
banner appears — you are never sent back through setup.

Supplying your own Google client (only needed if you are not using a build that
bundles one):
1. In the [Google Cloud Console](https://console.cloud.google.com/): create a
   project and enable the **Gmail API**.
2. **OAuth consent screen** (Google Auth Platform) → audience **External**. Add
   the scope `.../auth/gmail.readonly`. Then choose a publishing status:
   - **In production** (recommended): under **Audience**, press **Publish app**.
     Anyone with a Google account can sign in, and access does not expire
     weekly. Until Google verifies the app, users see *"Google hasn't verified
     this app"* and click through it, and at most 100 people can ever sign in
     to the project (the count never resets).
   - **Testing**: only people you add under **Test users** (up to 100) can sign
     in, and everyone has to reconnect every 7 days.
3. **Credentials → Create credentials → OAuth client ID → Web application.**
   Under *Authorised redirect URIs* add exactly:
   `http://127.0.0.1:8000/api/auth/google/callback`
   Web application, not Desktop app: a Desktop client's redirect URI is fixed at
   `http://localhost` and cannot be edited, so it cannot be pointed at this app's
   callback path. Google exempts `localhost`/`127.0.0.1` from its HTTPS rule, so
   a plain `http://` loopback URI is accepted here.
4. Download it as **`credentials.json`** into the project root. It is gitignored,
   and `jobpipe.spec` bundles it into the .exe.

Signing in only happens in the app. Connect Gmail there once and the
`python -m pipeline` command line reuses the same `token.json`.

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
- Whoever's `credentials.json` is bundled owns the Google project. Publish it
  (**In production**, see Gmail access above) so anyone can sign in; at most 100
  people ever can until Google verifies the app. In **Testing**, every user's
  Gmail address must be added as a Test user first.
- The .exe is unsigned, so Windows SmartScreen shows "unknown publisher" on
  first launch (**More info → Run anyway**).

Set `JOBPIPE_DATA_DIR` to override where data is stored; it wins over both the
packaged and the dev location, which makes a throwaway profile easy to test.

### Tests
```bash
pip install -r requirements-dev.txt
python -m pytest -q       # offline; LLM calls are mocked
```

After `python build_exe.py`, test the packaged app itself:
```bash
python smoke_exe.py          # offline: launch, first-run state, bulk actions, auto-exit
python smoke_exe.py --live   # also fit-scores and tailors one real resume (a few cents)
```
Quit Job Pipeline first: the smoke test needs port 8000. `--live` copies your key,
Gmail token, profile and fact bank into a temp folder and deletes it afterwards.

## Project structure

| Path | Role |
|------|------|
| `schemas.py` | Pydantic contracts for every LLM output |
| `llm.py` | One inference wrapper: model tiers, retries, JSON repair |
| `db.py` | SQLite: jobs / resumes / processed emails, dedup, archive, migrations |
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
| `smoke_exe.py` | Tests the built exe in a clean environment (`--live` also tailors a real resume) |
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
  warning when connecting Gmail, and at most 100 people can ever sign in to it.
- **One-page fit** uses a dependency-free height estimator, so it runs anywhere.
- Tailoring makes two quality-tier LLM calls per resume; fit-scoring makes one
  cheap call per new job.
