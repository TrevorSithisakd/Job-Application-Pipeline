# Google setup

The app reads job alerts through Gmail's read-only access. A packaged build
usually bundles a Google client (`credentials.json`), so users just press
**Connect Gmail**. This page is for anyone who wants their own: a developer, or
someone whose build has none.

1. In the [Google Cloud Console](https://console.cloud.google.com/): create a
   project and enable the **Gmail API**.
2. **OAuth consent screen** (Google Auth Platform) → audience **External**. Add
   the scope `.../auth/gmail.readonly`. Then choose a publishing status:
   - **In production**: under **Audience**, press **Publish app**.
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
   and `scripts/jobpipe.spec` bundles it into the .exe.

In a packaged build, put `credentials.json` in `%APPDATA%\JobPipeline\` instead
and restart the app: a client there wins over the bundled one.

## What users see

- **In production, unverified:** Google shows *"Google hasn't verified this
  app"*. Users click **Advanced**, then **Go to Job Pipeline**. The app only
  asks to read mail, never to send or delete it.
- **Testing:** test users see that the app *"hasn't been verified"* and click
  **Continue**. Anyone not on the test-user list gets *"Access blocked: app has
  not completed verification"*, and everyone reconnects every 7 days.
- **Either way:** if Google revokes access (a password change, or the user
  removes the app), a **Reconnect Gmail** banner appears and the board keeps
  working.

Publishing needs a home page, privacy policy and terms of service on a domain
you have verified with Google (Google Auth Platform → **Branding**). Testing
needs none of them.

Removing the warning and the 100-user cap means Google verification. Read-only
Gmail is a *restricted* scope, so verification needs a privacy policy, a
homepage and Google's review, and may need a paid security assessment.
