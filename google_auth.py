"""Google sign-in that finishes IN THE BROWSER, so the app never needs a terminal.

The old path (`stages/ingest.py:_gmail_service`) uses InstalledAppFlow.run_local_server():
it opens its own throwaway web server, blocks the calling thread until Google
redirects to it, and only then returns. That works from a CLI and cannot work
from a web request — the fetch would hang while a second server fought ours for
a port, and there is no terminal in a packaged .exe to run it from anyway.

So this module drives the same OAuth 2.0 authorization-code flow by hand, using
the app's OWN server as the redirect target:

  browser -> /api/auth/google/start -> 302 to Google -> user consents
          -> 302 back to /api/auth/google/callback?code=...&state=...
          -> we swap the code for tokens and write token.json

Three details that are easy to get wrong:

* The SAME Flow object must handle start and callback. It holds the PKCE
  `code_verifier`, a random secret generated at start and sent at token exchange
  to prove the caller is the one who began the flow. A fresh Flow would have a
  different verifier and Google would reject the exchange.
* `state` is the CSRF defence. Google echoes it back untouched, so a callback
  carrying a state we never issued did not come from a flow we started, and is
  refused. It doubles as the key for looking the Flow back up.
* `fetch_token(code=...)` is passed the bare code, never the full callback URL.
  oauthlib refuses to parse an http:// authorization response (it wants TLS),
  and our loopback redirect is plain http. Handing it the code skips that check.
  Google explicitly allows http on 127.0.0.1 loopback redirects.

LEARN: OAuth authorization-code flow, PKCE, state/CSRF, refresh tokens, and why
       an open-redirect whitelist matters on a callback.
"""
from __future__ import annotations

from google_auth_oauthlib.flow import Flow

import paths
from stages.ingest import SCOPES

# Must match a redirect URI registered on the Google client EXACTLY, including
# the port and path. The app is pinned to 127.0.0.1:8000 (run_app.py), so this is
# fixed rather than derived from the request — a redirect URI taken from an
# incoming Host header is a classic way to let someone else's host be registered.
REDIRECT_URI = "http://127.0.0.1:8000/api/auth/google/callback"

# Where the callback is allowed to send the browser afterwards. A whitelist, not
# a free-text `next` parameter: a callback that redirects anywhere it is told is
# an open redirect, which is how phishing links borrow a trusted domain.
RETURN_TARGETS = {"welcome", "settings"}

# state -> (Flow, return_target). In memory on purpose: an interrupted sign-in
# should die with the process, not linger on disk.
_pending: dict[str, tuple[Flow, str]] = {}

# A sign-in that is started and abandoned leaves an entry behind. Nobody opens
# hundreds, but an unbounded dict fed by an endpoint is still a leak, so the
# oldest are dropped once the list is implausibly long.
_MAX_PENDING = 8


def credentials_file_missing() -> bool:
    return not paths.CREDENTIALS_FILE.exists()


def start(return_to: str = "settings") -> str:
    """Begin a sign-in. Returns the Google URL to send the browser to."""
    if return_to not in RETURN_TARGETS:
        raise ValueError(f"unknown return target: {return_to!r}")
    if credentials_file_missing():
        raise FileNotFoundError(
            "credentials.json is missing — this build has no Google client to sign in with.")

    flow = Flow.from_client_secrets_file(
        str(paths.CREDENTIALS_FILE), scopes=SCOPES, redirect_uri=REDIRECT_URI)
    url, state = flow.authorization_url(
        # access_type=offline is what asks for a REFRESH token. Without it the
        # app gets an access token good for an hour and then goes silent.
        access_type="offline",
        # Google only returns a refresh token on the first consent for a client.
        # Forcing the consent screen means re-connecting after an expiry (which
        # happens weekly while the app is in Testing) actually yields a new one.
        prompt="consent",
        include_granted_scopes="true",
    )

    while len(_pending) >= _MAX_PENDING:
        _pending.pop(next(iter(_pending)))
    _pending[state] = (flow, return_to)
    return url


def return_target(state: str) -> str:
    """Where to send the browser back to. Falls back to settings for a state we
    do not recognise, so even a stray callback lands somewhere sensible."""
    entry = _pending.get(state)
    return entry[1] if entry else "settings"


def finish(state: str, code: str) -> str:
    """Complete the exchange and write token.json. Returns the return target.

    Raises ValueError for a state we did not issue — the CSRF check. Google's own
    errors (a reused or expired code) surface as the library's exceptions.
    """
    entry = _pending.pop(state, None)
    if entry is None:
        raise ValueError("unknown or expired sign-in attempt")
    flow, target = entry

    flow.fetch_token(code=code)
    paths.TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    paths.TOKEN_FILE.write_text(flow.credentials.to_json(), encoding="utf-8")
    return target
