"""Tests for the self-shutdown decision.

The app ships as a double-click .exe with no console, so the only way to stop it
is for it to notice the last browser tab is gone and stop itself. That decision
is the whole risk: too eager and an F5 refresh kills the server mid-session, too
lazy and the process lingers forever with no window to close.

So `should_exit` is a PURE function of five numbers, and every case below feeds
it explicit timestamps. No sleeping, no real clock, no flakiness — the suite can
explore "it is now 61 seconds since boot and 6 seconds since the last tab closed"
in microseconds. The stateful half (`connect`/`disconnect`) is tested separately,
and the timer thread is only ever pointed at a stub server: a test run must never
be able to shut itself down.
"""
from __future__ import annotations

import time

import pytest

from jobpipe import lifecycle, paths
from jobpipe.lifecycle import GRACE_DISCONNECT, GRACE_STARTUP, should_exit


BOOT = 1_000.0                            # arbitrary "process started" stamp
AFTER_GRACE = BOOT + GRACE_STARTUP + 1    # far enough in that startup is over


class StubServer:
    """Stands in for uvicorn.Server. The real shutdown contract is exactly this
    one attribute, so the tests never need a socket, a loop, or a port."""

    def __init__(self):
        self.should_exit = False


@pytest.fixture(autouse=True)
def clean_state():
    """Every test starts from a fresh, disarmed module and leaves it that way —
    a timer surviving into the next test could flip another test's stub."""
    lifecycle.disarm()
    lifecycle._reset()
    yield
    lifecycle.disarm()
    lifecycle._reset()


# --- should_exit: the pure decision ------------------------------------------

def test_stays_alive_during_the_startup_grace():
    """Nothing is connected yet, but the browser is still launching. Zero
    connections at t+1s means "not started yet", not "all tabs closed"."""
    assert should_exit(open_conns=0, last_disconnect_at=None, jobs_running=False,
                       started_at=BOOT, now=BOOT + 1.0) is False


def test_stays_alive_while_a_tab_is_open():
    assert should_exit(open_conns=1, last_disconnect_at=None, jobs_running=False,
                       started_at=BOOT, now=AFTER_GRACE) is False


def test_a_refresh_reconnects_inside_the_grace():
    """F5: the old socket closed 2s ago and the new one is already open. The
    live connection keeps the app up regardless of the stale disconnect stamp."""
    assert should_exit(open_conns=1, last_disconnect_at=AFTER_GRACE - 2.0,
                       jobs_running=False, started_at=BOOT,
                       now=AFTER_GRACE) is False


def test_stays_alive_just_after_a_disconnect():
    """Closed 2s ago, nothing back yet — still inside the reconnect window, so a
    slow refresh is not mistaken for a closed tab."""
    assert should_exit(open_conns=0, last_disconnect_at=AFTER_GRACE - 2.0,
                       jobs_running=False, started_at=BOOT,
                       now=AFTER_GRACE) is False


def test_exits_once_the_disconnect_grace_has_passed():
    assert should_exit(open_conns=0, last_disconnect_at=AFTER_GRACE - 6.0,
                       jobs_running=False, started_at=BOOT,
                       now=AFTER_GRACE) is True


def test_exits_exactly_on_the_disconnect_grace_boundary():
    assert should_exit(open_conns=0,
                       last_disconnect_at=AFTER_GRACE - GRACE_DISCONNECT,
                       jobs_running=False, started_at=BOOT,
                       now=AFTER_GRACE) is True


def test_startup_grace_ends_exactly_at_its_boundary():
    """At t = started_at + GRACE_STARTUP the grace is over, so an old disconnect
    counts from then on."""
    now = BOOT + GRACE_STARTUP
    assert should_exit(open_conns=0, last_disconnect_at=now - 10.0,
                       jobs_running=False, started_at=BOOT, now=now) is True


def test_stays_alive_while_a_job_runs():
    """A long ingest with every tab closed must not be killed — the user gets
    the results when they open the board again."""
    assert should_exit(open_conns=0, last_disconnect_at=AFTER_GRACE - 600.0,
                       jobs_running=True, started_at=BOOT,
                       now=AFTER_GRACE) is False


def test_stays_alive_when_nothing_ever_connected():
    """Past the startup grace with no connection ever made: the browser failed
    to launch, or the user is about to paste the URL by hand. Exiting here would
    make a mis-detected browser look like the app crashed on start."""
    assert should_exit(open_conns=0, last_disconnect_at=None, jobs_running=False,
                       started_at=BOOT, now=AFTER_GRACE) is False


# --- connect / disconnect: the counter ---------------------------------------

def test_the_count_rises_and_falls():
    assert lifecycle.open_connections() == 0
    assert lifecycle.connect() == 1
    assert lifecycle.connect() == 2      # a second tab
    assert lifecycle.open_connections() == 2
    assert lifecycle.disconnect() == 1
    assert lifecycle.disconnect() == 0
    assert lifecycle.open_connections() == 0


def test_the_count_never_goes_negative():
    """A double-fired disconnect (a handler's finally block running after the
    socket is already gone) must not push the count below zero: the next real
    connect() would then leave it at 0 and the app would exit with a tab open."""
    assert lifecycle.disconnect() == 0
    assert lifecycle.disconnect() == 0
    assert lifecycle.open_connections() == 0
    assert lifecycle.connect() == 1


def test_disconnect_stamps_the_time():
    assert lifecycle.last_disconnect() is None
    lifecycle.connect()
    assert lifecycle.last_disconnect() is None   # nothing has closed yet

    before = lifecycle.now()
    lifecycle.disconnect()
    stamped = lifecycle.last_disconnect()
    assert stamped is not None
    assert before <= stamped <= lifecycle.now()


def test_reset_clears_the_state():
    lifecycle.connect()
    lifecycle.disconnect()
    lifecycle._reset(now=BOOT)
    assert lifecycle.open_connections() == 0
    assert lifecycle.last_disconnect() is None
    assert lifecycle.started_at == BOOT


# --- arm / disarm / quit_now: the wiring (stub server only) ------------------

def test_quit_now_is_a_no_op_when_not_armed():
    """The launcher owns arming. Under pytest nothing is armed, so a stray
    quit_now() reports that there was nothing to stop instead of exploding."""
    assert lifecycle.quit_now() == "not-running"


def test_quit_now_shuts_down_the_armed_server():
    server = StubServer()
    lifecycle.arm(server, lambda: False)
    assert lifecycle.quit_now() == "stopping"
    assert server.should_exit is True


def test_quit_now_stops_a_registered_server_without_a_watchdog():
    """Dev runs keep auto-exit OFF (closing a tab mustn't kill the server you're
    working on), but the Quit button is an explicit request and must still work.
    Registering the server and arming the watchdog are separate acts."""
    server = StubServer()
    lifecycle.register(server, lambda: False)
    assert lifecycle._thread is None          # no watchdog was started
    assert lifecycle.quit_now() == "stopping"
    assert server.should_exit is True


def test_arm_twice_leaves_only_the_latest_server():
    """Re-arming replaces rather than stacks, so two timers can never race."""
    first, second = StubServer(), StubServer()
    lifecycle.arm(first, lambda: False)
    lifecycle.arm(second, lambda: False)
    assert lifecycle.quit_now() == "stopping"
    assert second.should_exit is True
    assert first.should_exit is False


def test_quit_is_refused_while_a_job_runs():
    """Quit must protect a running ingest the way the watchdog does. Jobs run in
    daemon threads, which die the instant the process exits, so stopping the
    server mid-ingest would cut the run off partway."""
    busy = {"now": True}
    server = StubServer()
    lifecycle.register(server, lambda: busy["now"])
    assert lifecycle.quit_now() == "busy"
    assert server.should_exit is False
    busy["now"] = False                       # the job finished; Quit again works
    assert lifecycle.quit_now() == "stopping"
    assert server.should_exit is True


def test_quit_treats_a_failing_job_probe_as_busy():
    """Same rule as the watchdog: a probe that raises can't say no work is
    running, so assume some is. A lingering app is recoverable; a killed run isn't."""
    def broken():
        raise RuntimeError("probe failed")
    server = StubServer()
    lifecycle.register(server, broken)
    assert lifecycle.quit_now() == "busy"
    assert server.should_exit is False


def test_disarm_is_safe_to_repeat():
    lifecycle.arm(StubServer(), lambda: False)
    lifecycle.disarm()
    lifecycle.disarm()
    assert lifecycle.quit_now() == "not-running"


def test_the_timer_stops_the_server_once_the_grace_expires():
    """The one end-to-end check of the armed path: a stub server, a boot time
    pushed far enough into the past that both graces are over, and a fast poll
    interval so the test finishes in milliseconds rather than seconds."""
    server = StubServer()
    lifecycle._reset(now=lifecycle.now() - GRACE_STARTUP - 10)
    lifecycle.connect()
    lifecycle.disconnect()
    lifecycle._last_disconnect_at = lifecycle.now() - GRACE_DISCONNECT - 1

    lifecycle.arm(server, lambda: False, interval=0.01)

    deadline = time.monotonic() + 5.0
    while not server.should_exit and time.monotonic() < deadline:
        time.sleep(0.01)
    assert server.should_exit is True


def test_the_timer_leaves_a_busy_server_alone():
    """Same setup, but a job is running — the watchdog must keep waiting."""
    server = StubServer()
    lifecycle._reset(now=lifecycle.now() - GRACE_STARTUP - 10)
    lifecycle._last_disconnect_at = lifecycle.now() - GRACE_DISCONNECT - 1

    lifecycle.arm(server, lambda: True, interval=0.01)

    time.sleep(0.2)          # many poll cycles at a 10ms interval
    assert server.should_exit is False


# --- the endpoints that drive it (api.py) -------------------------------------
# The pure decision above is only useful if the WebSocket endpoint actually keeps
# the count straight. These go through the real app.

def test_an_open_tab_is_counted_and_a_closed_one_is_not():
    """The whole liveness signal in one test: connecting increments, and leaving
    the `with` block (which closes the socket) decrements again."""
    from fastapi.testclient import TestClient
    from jobpipe import api

    lifecycle._reset()
    with TestClient(api.app) as client:
        with client.websocket_connect("/api/lifecycle/ws"):
            assert lifecycle.open_connections() == 1
        assert lifecycle.open_connections() == 0


def test_two_tabs_are_counted_separately():
    from fastapi.testclient import TestClient
    from jobpipe import api

    lifecycle._reset()
    with TestClient(api.app) as client:
        with client.websocket_connect("/api/lifecycle/ws"):
            with client.websocket_connect("/api/lifecycle/ws"):
                assert lifecycle.open_connections() == 2
            assert lifecycle.open_connections() == 1
        assert lifecycle.open_connections() == 0


def test_quit_is_harmless_when_nothing_armed_it():
    """Under pytest no server is armed, so the endpoint must report that rather
    than raising — the same path a stray request would take."""
    from fastapi.testclient import TestClient
    from jobpipe import api

    with TestClient(api.app) as client:
        assert client.post("/api/lifecycle/quit").json() == {"stopping": False, "reason": "not-running"}


def test_quit_stops_an_armed_server():
    from fastapi.testclient import TestClient
    from jobpipe import api

    server = StubServer()
    lifecycle.arm(server, lambda: False, interval=10)   # long interval: the
    with TestClient(api.app) as client:                 # button, not the timer
        assert client.post("/api/lifecycle/quit").json() == {"stopping": True, "reason": "stopping"}
    assert server.should_exit is True


def test_quit_endpoint_reports_busy_and_keeps_running():
    from fastapi.testclient import TestClient
    from jobpipe import api

    server = StubServer()
    lifecycle.register(server, lambda: True)
    with TestClient(api.app) as client:
        assert client.post("/api/lifecycle/quit").json() == {"stopping": False, "reason": "busy"}
    assert server.should_exit is False


def test_the_page_actually_opens_the_lifecycle_socket():
    """Guards the exact bug review caught: openLifeline() was defined and never
    called, so no tab ever connected, _open stayed 0, and a packaged app could
    never decide to exit — while every server-side test above still passed.

    There is no JS runtime in this suite, so this asserts the wiring exists in
    the page source. Crude, but it fails on the one mistake that is otherwise
    invisible until someone packages the app and watches Task Manager.
    """
    import re

    page = (paths.APP_DIR / "frontend" / "index.html").read_text(encoding="utf-8")
    assert "function openLifeline()" in page
    assert re.search(r"^\s*openLifeline\(\);", page, re.M), \
        "openLifeline() is defined but never called — the app can never auto-exit"
