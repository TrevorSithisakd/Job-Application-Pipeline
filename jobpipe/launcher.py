"""LAUNCHER. Starts the local web server, opens your browser, and gets out of the way.

Dev:      python -m jobpipe           (Quit button or Ctrl+C stops it; auto-exit is OFF)
Packaged: double-click Hired.exe (no console window; quits with the tab)

Everything unusual in this file exists because of the packaged build:

* **No console means no stdout.** A windowless PyInstaller build starts with
  `sys.stdout` and `sys.stderr` set to None, and uvicorn's logging writes to
  stderr the moment it starts — which raises before the server is up, so the app
  would die instantly and silently. Both are redirected to a log file first,
  which doubles as the thing a friend can send you when something breaks.
* **Fatal errors need a window.** With no console, a crash during startup is
  invisible. Windows' own message box (via ctypes, no dependency) is the only
  way to say "port 8000 is taken" to someone who never opened a terminal.
* **`from jobpipe.api import app`, not the string "jobpipe.api:app".** PyInstaller decides what
  to bundle by reading imports statically. A module named only inside a string
  is invisible to it, and the frozen app would fail with ModuleNotFoundError.
  The Server object is also needed directly, so lifecycle can ask it to stop.
* **Auto-exit is opt-in.** Frozen builds quit when the last tab closes. Your dev
  runs do not, or every closed tab would kill the server you are working on.
"""
from __future__ import annotations

import ctypes
import json
import os
import socket
import sys
import threading
import urllib.request
import webbrowser

HOST = "127.0.0.1"
PORT = 8000
URL = f"http://{HOST}:{PORT}"

FROZEN = getattr(sys, "frozen", False)

# 2 MB, then the old file is replaced. One rollover is enough: the log exists to
# explain a crash that just happened, not to keep history.
LOG_MAX_BYTES = 2_000_000


def _redirect_output() -> None:
    """Point stdout/stderr at DATA_DIR/logs/app.log. Must run BEFORE uvicorn."""
    from jobpipe import paths
    log_dir = paths.DATA_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "app.log"
    if log_file.exists() and log_file.stat().st_size > LOG_MAX_BYTES:
        log_file.replace(log_dir / "app.log.1")
    # line-buffered, so a crash still leaves the last lines on disk
    handle = open(log_file, "a", buffering=1, encoding="utf-8", errors="replace")
    sys.stdout = handle
    sys.stderr = handle


def _message_box(text: str, title: str = "Hired") -> None:
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(0, text, title, 0x10)   # MB_ICONERROR
    else:
        print(f"{title}: {text}", file=sys.__stderr__ or sys.stderr)


def _port_is_free() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((HOST, PORT))
            return True
        except OSError:
            return False


def _our_app_is_running() -> bool:
    """Is the thing on port 8000 this app? Only a reply we recognise counts."""
    try:
        with urllib.request.urlopen(f"{URL}/api/health", timeout=1.5) as response:
            # "job-pipeline" is the app's original name, kept as its identifier
            # so a new build still recognises an older copy on the port.
            return json.load(response).get("app") == "job-pipeline"
    except (OSError, ValueError):
        # OSError covers refused/timed out; ValueError covers a non-JSON reply
        # from whatever else is squatting on the port. Both mean "not us".
        return False


def main() -> int:
    if FROZEN:
        _redirect_output()

    # Double-clicking a second time should feel like switching back to the app,
    # not like a broken launch.
    if not _port_is_free():
        if _our_app_is_running():
            webbrowser.open(URL)
            return 0
        _message_box(
            f"Port {PORT} is already being used by another program.\n\n"
            "Close that program and start Hired again.")
        return 1

    try:
        import uvicorn
        from jobpipe import lifecycle
        from jobpipe.api import app, jobs_running
    except Exception as e:                      # noqa: BLE001 - see below
        # Deliberately broad, and only here: any import error at this point is
        # fatal and otherwise completely silent in a windowless build. The
        # message box is the only way the user learns anything at all.
        _message_box(f"Hired could not start.\n\n{type(e).__name__}: {e}")
        return 1

    config = uvicorn.Config(
        app, host=HOST, port=PORT, log_level="info",
        # No protocol-level pings. They exist to spot peers that died silently
        # across a network or proxy; on loopback there is neither, and the OS
        # closes a dead browser's sockets for us. This keeps an idle app at
        # literally zero traffic.
        ws_ping_interval=None, ws_ping_timeout=None,
    )
    server = uvicorn.Server(config)

    # Quit button: always available. Auto-exit on last tab closed: frozen only.
    lifecycle.register(server, jobs_running)
    auto_exit = FROZEN or os.environ.get("JOBPIPE_AUTO_EXIT") == "1"
    if auto_exit:
        lifecycle.arm(server, jobs_running)

    threading.Timer(1.2, lambda: webbrowser.open(URL)).start()
    if not FROZEN:
        print(f"Hired running at {URL}   (Ctrl+C to stop)")

    try:
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        lifecycle.disarm()
    return 0


if __name__ == "__main__":
    sys.exit(main())
