"""The GitHub release page, and what the app shows from it in What's new."""

import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import main
import release_notes
import updater

CHANGELOG = """# Changelog

## [Unreleased]

## [2.1.0-beta1] - 2027-01-05

Setup is easier.

### Highlights

- **Start sooner.** Dictate while a model downloads.

### Fixed

- The download percentage no longer jumps
  backwards.

## [2.0.0-beta1] - 2027-01-01

### Added

- Something older.
"""


class ReleasePageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.changelog = Path(folder.name) / "CHANGELOG.md"
        self.changelog.write_text(CHANGELOG, encoding="utf-8")
        self.installer = Path(folder.name) / "Dictate-Setup-2.1.0-beta1.exe"
        self.installer.write_bytes(b"x" * 2_000_000)
        self.page = release_notes.release_page("2.1.0-beta1", self.installer, self.changelog)

    def test_page_has_the_download_checksum_and_compare_link(self):
        base = "https://github.com/PLEXFX/dictate"
        self.assertTrue(self.page.startswith("Setup is easier."))
        self.assertIn(
            f"| Windows 11, 64-bit | Installer | [{self.installer.name}]"
            f"({base}/releases/download/v2.1.0-beta1/{self.installer.name}) | 2 MB |", self.page)
        self.assertIn(hashlib.sha256(self.installer.read_bytes()).hexdigest(), self.page)
        self.assertIn(f"{base}/compare/v2.0.0-beta1...v2.1.0-beta1", self.page)
        order = [self.page.index(h) for h in ("## Download", "## Highlights", "## All changes", "### Fixed", "## Verify")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn("Something older", self.page)

    def test_an_installer_for_another_version_is_refused(self):
        wrong = self.installer.with_name("Dictate-Setup-2.0.0-beta1.exe")
        self.installer.rename(wrong)
        with self.assertRaises(ValueError):
            release_notes.release_page("2.1.0-beta1", wrong, self.changelog)

    def test_whats_new_keeps_the_changes_and_drops_the_download_parts(self):
        import settings_window

        self.assertEqual(settings_window._release_note_groups(release_notes.visible_notes(self.page)), [
            ("Changes in this version", ["Setup is easier."]),
            ("Highlights", ["Start sooner. Dictate while a model downloads."]),
            ("Fixed", ["The download percentage no longer jumps backwards."]),
        ])

    def test_plain_notes_from_older_releases_are_unchanged(self):
        notes = "### Added\n\n- One\n- Two\n\n### Fixed\n\n- Downloads resume."
        self.assertEqual(release_notes.visible_notes(notes), notes)

    def test_visible_notes_are_the_same_when_cleaned_twice(self):
        once = release_notes.visible_notes(self.page)
        self.assertEqual(release_notes.visible_notes(once), once)

    def test_the_updater_cleans_before_it_shortens(self):
        """A long page must not lose real changes to the space the table took."""
        body = "## Download\n\n" + "| a | b |\n" * 1000 + "\n## Fixed\n\n- Kept."
        self.assertEqual(updater.notes_from_release(body), "## Fixed\n\n- Kept.")

    def test_notes_saved_by_the_previous_version_are_cleaned_too(self):
        """The old app writes the notice and the new one reads it, so reading has to clean."""
        self.assertEqual(
            main.whats_new_notes(self.page), release_notes.visible_notes(self.page))

    def test_empty_notes_fall_back_to_the_bundled_changelog(self):
        with patch.object(main, "current_release_notes", return_value="bundled"):
            self.assertEqual(main.whats_new_notes(None), "bundled")
            self.assertEqual(main.whats_new_notes("## Download\n\n| a |\n"), "bundled")


if __name__ == "__main__":
    unittest.main()
