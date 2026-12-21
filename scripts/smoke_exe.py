from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

# Smoke-test the built Windows app in a clean, isolated environment:
#     python scripts/smoke_exe.py           # offline checks
#     python scripts/smoke_exe.py --live    # also tailors one real resume
ROOT = Path(__file__).resolve().parent.parent          # the checkout
sys.path.insert(0, str(ROOT))                          # for `from jobpipe import lifecycle`
BUILT_APP = ROOT / "dist" / "JobPipeline"
BASE = "http://127.0.0.1:8000"
LIVE_SEED_FILES = [".env", "token.json", "data/settings.json", "data/profile.md", "data/fact_bank.md"]
LIVE_JD = (
    "Graduate Machine Learning Engineer. You will build and evaluate ML models in Python, "
    "write SQL against a cloud data warehouse, ship models behind APIs, and work with "
    "data scientists on experiments. Requirements: Python, pandas, scikit-learn or PyTorch, "
    "SQL, git. Nice to have: AWS, Docker, time-series forecasting."
)


class SmokeFailure(Exception):
    pass


class Report:
    def __init__(self) -> None:
        self.rows: list[tuple[str, bool, str]] = []

    def check(self, name: str, ok: bool, detail: object = "") -> bool:
        self.rows.append((name, bool(ok), "" if ok else str(detail)[:400]))
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  [{str(detail)[:400]}]"), flush=True)
        return bool(ok)

    def require(self, name: str, ok: bool, detail: object = "") -> None:
        if not self.check(name, ok, detail):
            raise SmokeFailure(name)

    @property
    def failed(self) -> list[str]:
        return [name for name, ok, _ in self.rows if not ok]


def http(method: str, path: str, body: object | None = None, timeout: float = 30.0) -> tuple[int, bytes]:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(BASE + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def http_json(method: str, path: str, body: object | None = None, timeout: float = 30.0) -> tuple[int, object]:
    status, raw = http(method, path, body, timeout)
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw.decode(errors="replace")


def port_in_use() -> bool:
    try:
        urllib.request.urlopen(BASE + "/api/health", timeout=1)
        return True
    except (OSError, ValueError):
        return False


def clean_environment(appdata: Path, browser_stub: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if k.upper() not in {"PATH", "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "JOBPIPE_DATA_DIR",
                                "LLM_API_KEY", "LLM_BASE_URL", "DEEPSEEK_API_KEY", "JOBPIPE_AUTO_EXIT"}}
    windir = os.environ.get("SystemRoot", r"C:\Windows")
    env["PATH"] = os.pathsep.join([str(Path(windir) / "System32"), windir])
    env["APPDATA"] = str(appdata)
    env["BROWSER"] = str(browser_stub)
    return env


def seed_live_data(data_dir: Path, report: Report) -> None:
    for relative in LIVE_SEED_FILES:
        source = ROOT / relative
        report.require(f"live seed file exists: {relative}", source.exists(), source)
        target = data_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def wait_for_health(process: subprocess.Popen, report: Report, timeout: float = 90.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if process.poll() is not None:
            report.require("app stays running after launch", False, f"exited with {process.returncode}")
        try:
            status, body = http_json("GET", "/api/health", timeout=2)
            if status == 200 and isinstance(body, dict) and body.get("app") == "job-pipeline":
                report.check("app answers /api/health", True)
                return
        except OSError:
            pass
        time.sleep(0.5)
    report.require("app answers /api/health", False, f"no answer in {timeout:.0f}s")


def check_static_and_empty_state(report: Report, live: bool) -> None:
    for path in ("/", "/styles.css"):
        status, _ = http("GET", path)
        report.check(f"GET {path} is 200", status == 200, status)
    status, setup = http_json("GET", "/api/setup/status")
    report.check("setup status answers", status == 200, setup)
    if live:
        report.check("seeded setup counts as complete", isinstance(setup, dict) and setup.get("completed") is True, setup)
    else:
        missing = set(setup.get("missing", [])) if isinstance(setup, dict) else set()
        report.check("fresh install lists every requirement as missing",
                     missing == {"key", "profile", "fact_bank", "resume_header", "gmail"}, setup)
        report.check("fresh install is not marked complete", setup.get("completed") is False, setup)
        status, jobs = http_json("GET", "/api/jobs")
        report.check("fresh install has no jobs", status == 200 and jobs == [], jobs)


def check_bad_provider_is_readable(report: Report) -> None:
    status, body = http_json("PUT", "/api/settings/provider",
                             {"base_url": "http://127.0.0.1:9/v1", "key": "sk-smoke-test-not-real"}, timeout=60)
    report.check("saving an unreachable provider is not a 5xx", status < 500, (status, body))
    status, body = http_json("GET", "/api/settings/provider/models", timeout=90)
    readable = isinstance(body, dict) and body.get("ok") is False and isinstance(body.get("error"), str) \
        and "Traceback" not in body["error"] and len(body["error"]) < 300
    report.check("unreachable provider gives a readable error", status == 200 and readable, (status, body))


def check_bulk_actions(report: Report, timeout: float) -> None:
    ids = []
    for title in ("Smoke Role A", "Smoke Role B"):
        status, job = http_json("POST", "/api/jobs", {"company": "Smoke Co", "title": title, "jd_text": "smoke"},
                                timeout=timeout)
        report.require(f"add role '{title}'", status == 200 and isinstance(job, dict) and "id" in job, (status, job))
        ids.append(job["id"])
    status, body = http_json("POST", "/api/jobs/bulk", {"ids": ids, "action": "archive"})
    report.check("bulk archive", status == 200 and body == {"affected": 2}, (status, body))
    status, archived = http_json("GET", "/api/jobs?archived=true")
    report.check("archived list shows them", status == 200 and {j["id"] for j in archived} >= set(ids), archived)
    status, body = http_json("POST", "/api/jobs/bulk", {"ids": ids[:1], "action": "unarchive"})
    report.check("bulk restore", status == 200 and body == {"affected": 1}, (status, body))
    status, body = http_json("POST", "/api/jobs/bulk", {"ids": ids, "action": "delete"})
    report.check("bulk delete", status == 200 and body == {"affected": 2}, (status, body))


def check_live_tailor(report: Report, scratch: Path) -> None:
    status, job = http_json("POST", "/api/jobs", {"company": "Smoke Test Pty Ltd",
                                                  "title": "Graduate Machine Learning Engineer",
                                                  "jd_text": LIVE_JD}, timeout=180)
    report.require("live: add and fit-score a role", status == 200 and isinstance(job, dict), (status, job))
    report.check("live: role received a fit score", job.get("fit_score") is not None, job.get("fit_score"))
    job_id = job["id"]
    # The temp copy of your settings may predate the resume header; tailoring
    # refuses without a name, so give this throwaway data dir one.
    _, current = http_json("GET", "/api/settings")
    if not (isinstance(current, dict) and current.get("resume_header", {}).get("name")):
        http_json("PUT", "/api/settings/resume-header", {"name": "Smoke Test", "contact": ""})
    try:
        started = time.time()
        status, result = http_json("POST", f"/api/jobs/{job_id}/tailor", timeout=600)
        report.require("live: tailor succeeds", status == 200 and isinstance(result, dict), (status, result))
        print(f"     tailored in {time.time() - started:.0f}s: v{result['version']}, "
              f"{result['pages']} page(s), grounded={result['grounded']}", flush=True)
        status, raw = http("GET", f"/api/resumes/{result['resume_id']}/docx", timeout=60)
        report.require("live: .docx downloads", status == 200 and raw[:2] == b"PK", (status, raw[:80]))
        docx_path = scratch / "smoke.docx"
        docx_path.write_bytes(raw)
        from docx import Document
        text = "\n".join(p.text for p in Document(str(docx_path)).paragraphs).strip()
        report.check("live: .docx opens and has text", len(text) > 200, len(text))
    finally:
        http_json("POST", "/api/jobs/bulk", {"ids": [job_id], "action": "delete"})


def check_exits_when_last_tab_closes(process: subprocess.Popen, report: Report, launched_at: float) -> None:
    from websockets.sync.client import connect
    from jobpipe import lifecycle
    with connect("ws://127.0.0.1:8000/api/lifecycle/ws", open_timeout=10):
        time.sleep(1.0)
    closed_at = time.time()
    exit_due = max(launched_at + lifecycle.GRACE_STARTUP, closed_at + lifecycle.GRACE_DISCONNECT)
    wait = exit_due - time.time() + 15.0
    print(f"     waiting up to {wait:.0f}s for the startup and disconnect graces to pass", flush=True)
    try:
        process.wait(timeout=wait)
        report.check("app exits after its last tab closes",
                     time.time() >= closed_at + lifecycle.GRACE_DISCONNECT - 1,
                     "exited before the disconnect grace")
    except subprocess.TimeoutExpired:
        report.check("app exits after its last tab closes", False,
                     f"still running {time.time() - closed_at:.0f}s after the tab closed")


def check_log(data_dir: Path, report: Report) -> None:
    log = data_dir / "logs" / "app.log"
    report.check("app.log was written", log.exists(), log)
    if log.exists():
        text = log.read_text(encoding="utf-8", errors="replace")
        report.check("app.log has no Traceback", "Traceback" not in text,
                     text[text.find("Traceback"):][:1500] if "Traceback" in text else "")
        report.check("app.log has no 5xx responses", " 500 " not in text and '" 500' not in text, "")


def remove_tree(path: Path, attempts: int = 20) -> bool:
    for _ in range(attempts):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return True
        time.sleep(0.5)
    return False


def run(live: bool, keep: bool, app_dir: Path) -> int:
    report = Report()
    exe_source = app_dir / "JobPipeline.exe"
    if not exe_source.exists():
        print(f"No build at {exe_source}. Run: python scripts/build_exe.py")
        return 2
    if port_in_use():
        print("Something is already answering on port 8000. Quit Job Pipeline first.")
        return 2

    scratch = Path(tempfile.mkdtemp(prefix="jobpipe-smoke-"))
    process = None
    try:
        app_copy = scratch / "Job Pipeline Copy"
        shutil.copytree(app_dir, app_copy)
        appdata = scratch / "Roaming"
        appdata.mkdir()
        data_dir = appdata / "JobPipeline"
        browser_stub = scratch / "noop.bat"
        browser_stub.write_text("@exit /b 0\r\n", encoding="ascii")
        if live:
            seed_live_data(data_dir, report)

        print(f"Launching {app_copy / 'JobPipeline.exe'}", flush=True)
        launched_at = time.time()
        process = subprocess.Popen([str(app_copy / "JobPipeline.exe")], cwd=str(app_copy),
                                   env=clean_environment(appdata, browser_stub))
        wait_for_health(process, report)
        check_static_and_empty_state(report, live)
        if live:
            check_live_tailor(report, scratch)
            check_bulk_actions(report, timeout=180)
        else:
            check_bad_provider_is_readable(report)
            check_bulk_actions(report, timeout=180)
        check_exits_when_last_tab_closes(process, report, launched_at)
        report.check("data stayed in the temp APPDATA",
                     (data_dir / "applications.db").exists(), data_dir)
        check_log(data_dir, report)
    except SmokeFailure:
        pass
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait(10)
        if keep:
            print(f"Kept {scratch}")
        else:
            report.check("temp folder removed", remove_tree(scratch),
                         f"{scratch} is still on disk; delete it by hand" + (" (it holds copied secrets)" if live else ""))

    total, failed = len(report.rows), report.failed
    print(f"\n{total - len(failed)}/{total} checks passed" + (f"; failed: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke-test the built Windows app in a clean environment.")
    parser.add_argument("--live", action="store_true",
                        help="seed the temp data dir from this checkout's key, Gmail token, profile and "
                             "fact bank, then fit-score, tailor and download a real resume (costs a few cents)")
    parser.add_argument("--keep", action="store_true", help="keep the temp folder for inspection")
    parser.add_argument("--app-dir", type=Path, default=BUILT_APP, help="folder holding JobPipeline.exe")
    args = parser.parse_args()
    return run(args.live, args.keep, args.app_dir)


if __name__ == "__main__":
    sys.exit(main())
