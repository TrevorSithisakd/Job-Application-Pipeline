"""The browser sign-in flow, with Google faked out.

Nothing here talks to Google. `Flow` is replaced by a stand-in that records what
it was asked to do, which is enough to pin down the parts we actually got wrong
in review: that the SAME flow object completes the exchange (PKCE), that a state
we never issued is refused, and that the browser is only ever sent somewhere on
our own whitelist.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import api
import db
import google_auth
import llm
import paths
import settings


class FakeFlow:
    """Stands in for google_auth_oauthlib.flow.Flow.

    `instances` records every flow built, so a test can assert the one that
    finished the exchange is the one that started it — the PKCE code_verifier
    lives on that object, so a second flow would be rejected by Google.
    """
    instances: list["FakeFlow"] = []

    def __init__(self, scopes, redirect_uri):
        self.scopes = scopes
        self.redirect_uri = redirect_uri
        self.exchanged_code = None
        self.auth_kwargs = None
        FakeFlow.instances.append(self)

    @classmethod
    def from_client_secrets_file(cls, path, scopes, redirect_uri):
        return cls(scopes, redirect_uri)

    def authorization_url(self, **kwargs):
        self.auth_kwargs = kwargs
        n = len(FakeFlow.instances)
        return (f"https://accounts.google.com/o/oauth2/auth?state=state-{n}", f"state-{n}")

    def fetch_token(self, code=None, **kwargs):
        self.exchanged_code = code

    @property
    def credentials(self):
        flow = self

        class _Creds:
            def to_json(self):
                return '{"token": "fake", "refresh_token": "fake-refresh"}'
        return _Creds()


@pytest.fixture
def client(tmp_path, monkeypatch):
    """The app with Google replaced and every file path pointed at tmp_path."""
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(paths, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(settings, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(llm, "_client", None)

    creds = tmp_path / "credentials.json"
    creds.write_text('{"installed": {"client_id": "fake"}}', encoding="utf-8")
    monkeypatch.setattr(paths, "CREDENTIALS_FILE", creds)
    monkeypatch.setattr(paths, "TOKEN_FILE", tmp_path / "token.json")

    monkeypatch.setattr(google_auth, "Flow", FakeFlow)
    FakeFlow.instances.clear()
    google_auth._pending.clear()

    db.init()
    # follow_redirects=False or the test would chase the 302 to google.com.
    return TestClient(api.app, follow_redirects=False)


def _start(client, return_to="settings"):
    r = client.get(f"/api/auth/google/start?return_to={return_to}")
    assert r.status_code == 302
    return FakeFlow.instances[-1], f"state-{len(FakeFlow.instances)}"


def test_start_sends_the_browser_to_google(client):
    r = client.get("/api/auth/google/start?return_to=welcome")
    assert r.status_code == 302
    assert r.headers["location"].startswith("https://accounts.google.com/")


def test_start_asks_for_a_refresh_token(client):
    """access_type=offline is what makes Google issue a refresh token. Without
    it the app works for an hour and then silently stops ingesting."""
    flow, _ = _start(client)
    assert flow.auth_kwargs["access_type"] == "offline"
    assert flow.auth_kwargs["prompt"] == "consent"


def test_the_callback_completes_the_flow_that_started_it(client):
    """The PKCE verifier lives on the Flow object, so the exchange has to happen
    on the same instance the authorization URL came from."""
    flow, state = _start(client, "welcome")
    r = client.get(f"/api/auth/google/callback?state={state}&code=auth-code-123")
    assert r.status_code == 302
    assert flow.exchanged_code == "auth-code-123"
    assert FakeFlow.instances == [flow], "no second flow should have been built"


def test_a_successful_callback_writes_the_token_and_returns_to_the_wizard(client):
    _, state = _start(client, "welcome")
    r = client.get(f"/api/auth/google/callback?state={state}&code=abc")
    assert r.headers["location"] == "/?gmail=ok#/welcome"
    assert "refresh_token" in paths.TOKEN_FILE.read_text(encoding="utf-8")


def test_an_unknown_state_is_refused(client):
    """The CSRF check. A callback whose state we never issued did not come from
    a sign-in this app started, so it must not be exchanged."""
    r = client.get("/api/auth/google/callback?state=not-one-of-ours&code=abc")
    assert r.status_code == 400
    assert not paths.TOKEN_FILE.exists()


def test_a_state_cannot_be_replayed(client):
    _, state = _start(client)
    client.get(f"/api/auth/google/callback?state={state}&code=abc")
    again = client.get(f"/api/auth/google/callback?state={state}&code=abc")
    assert again.status_code == 400, "a consumed state must not work twice"


def test_the_user_pressing_cancel_is_not_an_error_page(client):
    _, state = _start(client, "welcome")
    r = client.get(f"/api/auth/google/callback?state={state}&error=access_denied")
    assert r.status_code == 302
    assert r.headers["location"] == "/?gmail=error#/welcome"


def test_return_to_is_a_whitelist(client):
    """Otherwise the callback is an open redirect: a link that sends people to
    an attacker's page while appearing to come from this app."""
    r = client.get("/api/auth/google/start?return_to=https://evil.example.com")
    assert r.status_code == 400
    assert not FakeFlow.instances


def test_a_build_without_credentials_says_so(client, monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "CREDENTIALS_FILE", tmp_path / "gone.json")
    r = client.get("/api/auth/google/start")
    assert r.status_code == 409
    assert "credentials.json" in r.json()["detail"]
