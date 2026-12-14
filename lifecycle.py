"""When does a windowless app get to stop itself?

The pipeline ships as a double-click .exe with no console window. There is no
Ctrl-C, no taskbar entry to close, no obvious way to quit — so if the process
does not notice it has been abandoned, it runs forever in Task Manager. This
module owns that one decision.

LIVENESS IS EVENT-DRIVEN, NOT POLLED. Every open tab holds a single WebSocket
open for its whole life and sends nothing on it. "Is a user still here" then
reduces to "is that socket still open", which the OS answers for us: closing the
tab, navigating away, quitting the browser or killing it from Task Manager all
tear the socket down, because the kernel closes a dead process's sockets. The
alternative — a heartbeat the page posts every N seconds — is strictly worse:
it burns a request per tab per interval, it still cannot tell "browser died"
from "laptop slept", and it fails open (a missed beat looks like death) exactly
when you least want the server to quit. So api.py only calls connect() and
disconnect(); no traffic flows in between.

Two graces guard the two ways the naive rule ("zero connections -> quit") gets
it wrong:

  GRACE_STARTUP (60s)    Between "server listening" and "first tab connected"
                         there is a browser launch, which on a cold Windows box
                         with a slow profile can take tens of seconds. Zero
                         connections during that window means "not yet", not
                         "all gone". 60s is generous on purpose: quitting early
                         here looks exactly like a crash on startup.

  GRACE_DISCONNECT (5s)  An F5 refresh IS a disconnect — the old socket closes
                         before the new page opens its own. So does clicking a
                         link and coming back. The reconnect lands in tens of
                         milliseconds on localhost, so 5s is orders of magnitude
                         of headroom while still feeling instant to a user who
                         really did close the last tab.

`should_exit` is deliberately PURE: it reads no clock and no globals, it just
takes five numbers. That is what makes the risky part of this feature testable
in microseconds instead of by sitting through real 60-second waits, and it is a
pattern worth copying — push the I/O to the edges, keep the decision a function.

The timer that feeds it the real clock is armed by the LAUNCHER (run_app.py),
never at import. If arming happened on import, then `import lifecycle` inside a
pytest run would start a thread that sees zero connections, waits out the grace,
and shuts the test process down — a test suite that kills itself. Arming is an
explicit act of the one caller that owns a server.

LEARN: event-driven vs polled liveness, pure functions at the core of a risky
       decision, why grace periods exist, daemon threads and cooperative
       shutdown, monotonic vs wall-clock time.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

# Seconds. Module-level so callers and tests read the same numbers rather than
# hardcoding their own copy (see the docstring for why these values).
GRACE_STARTUP = 60.0
GRACE_DISCONNECT = 5.0

# How often the watchdog re-asks the question. "5 seconds have passed" is not an
# event anything can wake us for, so this one thing has to be polled — but it is
# a thread waiting on a timer, not a request crossing the network.
CHECK_INTERVAL = 1.0


_clock = time.monotonic     # bound once, so _reset() can still reach it past
                            # the `now` parameter that shadows the name below.


def now() -> float:
    """The clock this module measures elapsed time with.

    time.monotonic(), not time.time(): a wall clock can jump backwards (NTP
    correction, the user fixing their timezone, a laptop resuming from sleep),
    and a backwards jump of more than 60s would make the startup grace restart
    or, worse, make a 5-second window look like it had already expired. Monotonic
    time only ever moves forward.
    """
    return _clock()


# --- live state ---------------------------------------------------------------
# Guarded by _lock: uvicorn serves WebSocket handlers concurrently, so two tabs
# opening at once would otherwise race on the read-modify-write of _open.

_lock = threading.Lock()
_open = 0
_last_disconnect_at: float | None = None
started_at = now()


def connect() -> int:
    """Register a newly opened tab. Returns the new connection count."""
    global _open
    with _lock:
        _open += 1
        return _open


def disconnect() -> int:
    """Register a closed tab and stamp the time. Returns the new count.

    Clamped at zero: a handler's cleanup can fire twice for one socket (uvicorn
    unwinding a connection that is already gone), and a count driven negative
    would mean the next genuine connect() still reads 0 — the app would then
    quit with a tab wide open. Counting connections is exactly the place where
    "can this be called more than once?" has to be answered defensively.

    The stamp is not cleared by connect(): should_exit checks open_conns first,
    so a stale timestamp is unreachable while anything is connected, and the
    next disconnect overwrites it anyway.
    """
    global _open, _last_disconnect_at
    with _lock:
        _open = max(0, _open - 1)
        _last_disconnect_at = now()
        return _open


def open_connections() -> int:
    with _lock:
        return _open


def last_disconnect() -> float | None:
    """When the most recent tab closed, or None if none ever has."""
    with _lock:
        return _last_disconnect_at


# --- the decision (pure) ------------------------------------------------------

def should_exit(open_conns: int, last_disconnect_at: float | None,
                jobs_running: bool, started_at: float, now: float) -> bool:
    """Is it safe to stop the server?

    Pure by design: no clock, no globals, no side effects. Every caller passes
    its own numbers, which is why the whole risk surface of this feature can be
    tested without waiting a single real second.

    The four "stay alive" rules are checked before the one "exit" rule, because
    the failure modes are not symmetric: staying up too long wastes a little
    memory, shutting down too early loses the user's work.
    """
    if now - started_at < GRACE_STARTUP:
        return False            # the browser may still be opening the first tab
    if open_conns > 0:
        return False            # someone is looking at it
    if jobs_running:
        return False            # never kill a running ingest / rescore / scan
    if last_disconnect_at is None:
        return False            # nothing ever connected; don't guess it failed
    return now - last_disconnect_at >= GRACE_DISCONNECT


# --- the watchdog (armed by the launcher only) --------------------------------

_server = None                          # uvicorn.Server, once armed
_jobs_running: Callable[[], bool] | None = None
_stop: threading.Event | None = None
_thread: threading.Thread | None = None


def register(server, jobs_running: Callable[[], bool]) -> None:
    """Tell this module which server the Quit button stops, and how to ask
    whether work is running. EVERY run calls this.

    Kept separate from arm() on purpose. Knowing the server (so an explicit
    Quit works) and watching for abandoned tabs (auto-exit) are two different
    jobs. When one function did both, dev runs that left auto-exit off also
    lost the Quit button, and the page then claimed the app had closed.
    """
    global _server, _jobs_running
    _server, _jobs_running = server, jobs_running


def _busy(jobs_running: Callable[[], bool] | None) -> bool:
    """Is a background run in flight? The ONE check both exits use (the
    watchdog and the Quit button), so they can't drift apart again: Quit once
    skipped it and would have killed a running ingest.

    A probe that raises tells us nothing about whether work is in flight, so
    assume it is: a lingering process is recoverable, a killed ingest is not.
    Reported, not swallowed, but not fatal either.
    """
    if jobs_running is None:
        return False
    try:
        return bool(jobs_running())
    except Exception as e:
        print(f"lifecycle: jobs_running probe failed, assuming busy "
              f"({type(e).__name__}: {e})")
        return True


def arm(server, jobs_running, interval: float = CHECK_INTERVAL) -> None:
    """Start watching. Called by run_app.py after it has a uvicorn.Server.

    `server` needs nothing but a `should_exit` attribute — that IS uvicorn's
    graceful shutdown switch: the serve loop notices it, finishes in-flight
    requests, closes the sockets and returns. Setting it beats os._exit() (which
    would abandon a half-written SQLite transaction) and beats sys.exit() from a
    thread (which only unwinds that thread). It also keeps this module free of
    any uvicorn import, so the tests can pass a three-line stub.

    `jobs_running` is a zero-argument callable, not a boolean, because the
    answer changes every second — capturing its value here would freeze it.

    `interval` is a seam for tests; production calls arm(server, jobs_running).
    Re-arming replaces the previous watchdog rather than adding a second one.
    """
    global _server, _jobs_running, _stop, _thread

    disarm()
    register(server, jobs_running)
    _stop = threading.Event()
    # daemon=True: if the server dies some other way, this thread must not be
    # the thing keeping a windowless process alive.
    _thread = threading.Thread(target=_watch, args=(_stop, server, jobs_running,
                                                    interval),
                               name="lifecycle-watchdog", daemon=True)
    _thread.start()


def disarm() -> None:
    """Stop watching. Idempotent, so the launcher can call it on any exit path."""
    global _server, _jobs_running, _stop, _thread

    if _stop is not None:
        _stop.set()
    _server = _jobs_running = _stop = _thread = None


def quit_now() -> str:
    """Shut down now, skipping both graces. Backs the "Quit" button.

    Returns what happened, so the page can say the right thing:
      "stopping"     the server is shutting down
      "busy"         a background run is in flight; nothing was stopped
      "not-running"  no server registered (pytest, or a stray call): a no-op
    """
    server = _server
    if server is None:
        return "not-running"
    if _busy(_jobs_running):
        return "busy"           # stay registered, so Quit works once it finishes
    disarm()                    # the watchdog has nothing left to decide
    server.should_exit = True
    return "stopping"


def _watch(stop: threading.Event, server, jobs_running: Callable[[], bool],
           interval: float) -> None:
    """Re-ask should_exit every `interval` seconds until it says yes.

    The event, server and callable are passed in rather than read from globals
    each loop: a re-arm swaps the globals, and this thread should then run out
    on its own stop event instead of half-acting on the new server's behalf.
    """
    while not stop.wait(interval):
        # _busy never raises: a dead watchdog thread would mean the app never exits.
        busy = _busy(jobs_running)

        with _lock:
            conns, last = _open, _last_disconnect_at

        if should_exit(conns, last, busy, started_at, now()):
            server.should_exit = True
            return


# --- test support -------------------------------------------------------------

def _reset(now: float | None = None) -> None:
    """Restore a just-imported module. For tests only.

    `now` overrides the recorded start time, which is how a test pretends the
    process booted 70 seconds ago without sleeping for 70 seconds.
    """
    global _open, _last_disconnect_at, started_at
    with _lock:
        _open = 0
        _last_disconnect_at = None
    started_at = _clock() if now is None else now
