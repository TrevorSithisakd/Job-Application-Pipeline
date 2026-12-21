"""Build the Windows app: `python scripts/build_exe.py`.

Produces `dist/JobPipeline/JobPipeline.exe` and zips that folder into
`JobPipeline-win64.zip`, which is the single file you send to a friend.

Python rather than a .bat file on purpose: the .bat this repo used to ship was
one more thing to explain, and this runs the same way on any machine with the
project's venv. Everything it does is checked, so a missing dependency or a
failed build says so instead of leaving a stale dist/ folder that looks fine.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # the checkout
DIST = ROOT / "dist" / "JobPipeline"
ZIP_BASE = ROOT / "JobPipeline-win64"


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller is not installed. Run:\n"
              "  python -m pip install -r requirements-dev.txt")
        return 1

    if not (ROOT / "credentials.json").exists():
        # Not fatal: the build works, but the app inside it cannot sign in to
        # Gmail, which is one of the four things setup requires.
        print("WARNING: credentials.json is missing — the build will have no "
              "Google client, so friends will not be able to connect Gmail.")

    # Stale output is worse than no output: a failed build that leaves the old
    # dist/ in place is indistinguishable from a successful one.
    for path in (ROOT / "build", ROOT / "dist"):
        shutil.rmtree(path, ignore_errors=True)

    print("Running PyInstaller…")
    result = subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "scripts/jobpipe.spec"],
        cwd=ROOT)
    if result.returncode != 0:
        print("PyInstaller failed — see the output above.")
        return result.returncode

    exe = DIST / "JobPipeline.exe"
    if not exe.exists():
        print(f"Build finished but {exe} is missing.")
        return 1

    print("Zipping…")
    archive = shutil.make_archive(str(ZIP_BASE), "zip", root_dir=DIST.parent,
                                  base_dir=DIST.name)
    size_mb = Path(archive).stat().st_size / 1_000_000
    print(f"\nDone.\n  App: {exe}\n  Send: {archive}  ({size_mb:.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
