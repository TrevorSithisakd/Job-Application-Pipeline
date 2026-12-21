# Changelog

Each version's section becomes the notes of its GitHub release. Add a section
here before tagging a new version (see [Publish a release](docs/DEVELOPMENT.md#publish-a-release)).

## 0.1.1-alpha

- **Renamed to Hired.** The app is now `Hired.exe`, downloaded as
  `Hired-win64.zip`, with a new icon.
- **Your data carries over.** It stays in `%APPDATA%\JobPipeline`, so unzip the
  new version, delete the old `JobPipeline` app folder, and your roles, resumes
  and settings are all still there.

## 0.1.0-alpha

The first alpha: everything below works, but it has had little use outside the
developer's own PC. Expect rough edges, and please report problems as
[issues](https://github.com/TrevorSithisakd/Job-Application-Pipeline/issues).
Gmail sign-in is limited to people added as test users, who reconnect weekly.

- **Find roles:** reads job-alert emails from Gmail (read-only), extracts every
  posting from digest emails, and skips emails and roles it has already handled.
- **Judge fit:** scores each role from 0 to 100 against your profile, your ideal
  job and your own scoring criteria, with a rationale and missing keywords.
- **Write resumes:** drafts a one-page resume for a role using only facts from
  your fact bank, checks every claim against it, and renders a `.docx`. Build
  the fact bank by uploading the resume you already have.
- **Manage the board:** drag roles between statuses, multi-select, archive,
  and auto-archive rejected roles.
- **Any OpenAI-compatible AI provider:** DeepSeek, OpenAI, Google Gemini,
  OpenRouter or a custom URL.
- **Your name on your resumes:** the resume header (name and contact line) is a
  setting, filled in from your uploaded resume.
- **A Windows app:** a first-run setup wizard, no console window, data kept in
  `%APPDATA%\JobPipeline`, and it quits when you close the last tab.
