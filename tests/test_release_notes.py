"""The release workflow publishes a version's CHANGELOG section as its notes."""
import importlib.util
from pathlib import Path

import jobpipe

_spec = importlib.util.spec_from_file_location(
    "release_notes", Path(__file__).resolve().parents[1] / "scripts" / "release_notes.py")
release_notes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release_notes)

CHANGELOG = """# Changelog

Intro text.

## 1.1.0

- New thing.

## 1.0.0

- First release.
"""


def test_section_is_the_body_up_to_the_next_version():
    assert release_notes.section(CHANGELOG, "1.1.0") == "- New thing.\n"
    assert release_notes.section(CHANGELOG, "1.0.0") == "- First release.\n"


def test_a_pre_release_version_is_matched_exactly():
    text = "## 0.1.0-alpha\n\n- Alpha.\n\n## 0.1.0\n\n- Final.\n"
    assert release_notes.section(text, "0.1.0-alpha") == "- Alpha.\n"
    assert release_notes.section(text, "0.1.0") == "- Final.\n"


def test_a_missing_version_has_no_notes():
    assert release_notes.section(CHANGELOG, "2.0.0") is None
    assert release_notes.section(CHANGELOG, "1.0") is None


def test_the_current_version_has_notes():
    """Guards the release: bumping __version__ without a CHANGELOG entry fails here."""
    text = release_notes.CHANGELOG.read_text(encoding="utf-8")
    assert release_notes.section(text, jobpipe.__version__)
