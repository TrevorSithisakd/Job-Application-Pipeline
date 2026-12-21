"""Print one version's section of CHANGELOG.md, for the release workflow.

    python scripts/release_notes.py 0.1.0-alpha > notes.md

Exits non-zero when the version has no section, so a release can't go out
without notes.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"


def section(text: str, version: str) -> str | None:
    """The body under `## <version>` up to the next `## ` heading, or None."""
    match = re.search(rf"^## \[?v?{re.escape(version)}\]?(?:[ \t].*)?$(.*?)(?=^## |\Z)",
                      text, flags=re.M | re.S)
    if not match or not match.group(1).strip():
        return None
    return match.group(1).strip() + "\n"


def main() -> int:
    version = sys.argv[1].removeprefix("v")
    notes = section(CHANGELOG.read_text(encoding="utf-8"), version)
    if notes is None:
        print(f"CHANGELOG.md has no section for {version}.", file=sys.stderr)
        return 1
    sys.stdout.write(notes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
