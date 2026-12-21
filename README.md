<p align="center"><img src="jobpipe/frontend/icon.png" width="96" alt=""></p>

<h1 align="center">Hired</h1>

<p align="center"><strong>Turns your job-alert inbox into tailored, fact-checked resumes.</strong><br>
Runs on your computer. Your inbox, resumes and keys never leave it.</p>

<p align="center"><em>Alpha: early and still changing. Expect rough edges, and please
<a href="https://github.com/TrevorSithisakd/Job-Application-Pipeline/issues">report problems</a>.</em></p>

<p align="center"><a href="https://github.com/TrevorSithisakd/Job-Application-Pipeline/releases"><strong>Download for Windows</strong></a>
&nbsp;·&nbsp; <a href="docs/DEVELOPMENT.md">Run from source</a>
&nbsp;·&nbsp; <a href="CHANGELOG.md">What's new</a></p>

![The Hired board](docs/screenshot.png)

**Gmail alerts → every posting extracted → fit-scored against you → a tailored
one-page resume, every claim checked against your own facts → you approve →
download a `.docx`.**

## Quick start (Windows)

No Python, no terminal.

1. **Before you start**, send the person who shared the app with you the Gmail
   address you will use. While the app is in Google's Testing mode, Google only
   lets addresses they have added sign in.
2. **Download** `Hired-win64.zip` from the
   [Releases page](https://github.com/TrevorSithisakd/Job-Application-Pipeline/releases) (the newest version is at the top)
   and **unzip** it anywhere (Desktop is fine). Open the `Hired` folder.
3. **Double-click `Hired.exe`.** Windows may say *"Windows protected your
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
     bank, check every line, and save. Check the name and contact line it fills
     in for the top of your resumes and press **Save Header**. Replace the
     example profile with a few lines about you and what you want.
   - The last three steps (ideal job, fit criteria, email sources) are optional.
5. **Use the board.** Press **Run Pipeline** to pull the last few days of job
   alerts. Open a role to paste the full job description and press **Tailor
   Resume**. Ctrl-click or Shift-click roles to select several, then archive,
   delete or move them together. Archived roles stay under **Archived** until
   you restore or delete them.

**Closing it:** close the browser tab, or press **Quit…**. The app stops by
itself when no tab is open. Double-click the exe again to come back.

**Your data** (your roles, resumes, key and Gmail sign-in) is stored in
`%APPDATA%\JobPipeline` on your computer only (the folder keeps the app's
original name, Job Pipeline). Deleting the app folder doesn't remove it, and a
newer version of the app picks it up again.

**If something goes wrong,** open an
[issue](https://github.com/TrevorSithisakd/Job-Application-Pipeline/issues) and
attach `%APPDATA%\JobPipeline\logs\app.log`. It lists the roles the app has
seen, so read it before you share it.

---

## Features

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
- A **Windows app** (`Hired.exe`): no Python, no console window. It opens
  your browser, keeps your data in `%APPDATA%\JobPipeline`, and stops by itself
  when the last tab closes.

## Privacy

Everything runs on your machine. Your roles, resumes, API key and Gmail sign-in
are stored in `%APPDATA%\JobPipeline` (in a source checkout, next to the code,
where `.gitignore` keeps them out of git). The app talks only to Google, to read
your job alerts, and to the AI provider you choose, to score roles and draft
resumes.

## More

- [Development](docs/DEVELOPMENT.md): how it works, running from source, tests, building and releasing
- [Google setup](docs/GOOGLE_SETUP.md): using your own Google client
- [Roadmap](docs/ROADMAP.md) and [changelog](CHANGELOG.md)
