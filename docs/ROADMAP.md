# Roadmap

**Now: alpha (0.1.0-alpha).** Everything listed under
[Features](../README.md#features) is built and passes the automated checks,
including a Windows build that is launched and smoke-tested on every change.
What's left is hands-on: a Gmail sign-in on a fresh install and first runs on
friends' PCs.

**Before 1.0:** first runs on friends' PCs and fixes from their feedback, then
publishing the Google project (a home page, privacy policy and terms of service on
a verified domain) so Gmail no longer needs test users or a weekly reconnect.

**Next**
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

**Phase 2: a local model (research)**
- Can a small, free-to-download model running on your own GPU match a cloud
  model at grounded resume tailoring? The plan is to distil one from the cloud
  model's output, train it locally on synthetic and real applications, and
  measure it against an evaluation set.
- If it holds up, it ships as a **bring-your-own local model** option (Ollama,
  LM Studio and similar), so the app can run with no API key and nothing leaving
  your machine.
