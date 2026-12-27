"""Release notes: the GitHub release page, and what Dictate shows from it.

CHANGELOG.md is the single source. Before creating a GitHub release, move the
finished Unreleased entries under the matching version heading, build the
installer, then run scripts/prepare-release-notes.bat and paste the copied text into
the release body. A one-line summary directly under the version heading and a
"### Highlights" list are optional and go to the top of the page.

The updater carries that page through to the installed version, where
visible_notes() leaves out the parts that only make sense on GitHub.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from version import VERSION

ROOT = Path(__file__).resolve().parents[1]
CHANGELOG = ROOT / "CHANGELOG.md"
PYPROJECT = ROOT / "pyproject.toml"
INSTALLER = ROOT / "installer" / "dictate.iss"
REPO_URL = "https://github.com/PLEXFX/dictate"
# Sections of the release page that What's new leaves out.
GITHUB_ONLY_SECTIONS = {"download", "verify the download"}
VERSION_HEADING = re.compile(r"^## \[(?P<version>[^]]+)\](?:\s+-.*)?$", re.MULTILINE)
INSTALLER_VERSION = re.compile(r'#define MyAppVersion "(?P<version>[^"]+)"')


def notes_for_version(version: str, changelog: Path = CHANGELOG) -> str:
    """Return one released changelog section, without its version heading."""
    text = changelog.read_text(encoding="utf-8")
    headings = list(VERSION_HEADING.finditer(text))
    for index, heading in enumerate(headings):
        if heading.group("version") != version:
            continue
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        notes = text[heading.end() : end].strip()
        if notes:
            return notes
        raise ValueError(f"{version} has no release notes in {changelog.name}.")
    raise ValueError(
        f"No released {version} section found in {changelog.name}. "
        "Move the finished Unreleased notes beneath its version heading first."
    )


def visible_notes(page: str) -> str:
    """The changes only, for the What's new window.

    Leaves out the download and checksum sections, tables, code blocks and the
    changelog link. Notes made only of headings and bullets come back unchanged.
    """
    kept: list[str] = []
    skip_level = 0  # inside a left-out section, the heading level that started it
    in_code = False
    for line in page.replace("\r\n", "\n").split("\n"):
        text = line.strip()
        if text.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        heading = re.match(r"(#{1,6})\s+(.*)", text)
        if heading:
            level = len(heading.group(1))
            if skip_level and level > skip_level:
                continue
            skip_level = level if heading.group(2).strip().casefold() in GITHUB_ONLY_SECTIONS else 0
        if skip_level or text.startswith("|") or text.casefold().startswith("**full changelog"):
            continue
        kept.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


def release_page(version: str, installer: Path, changelog: Path = CHANGELOG) -> str:
    """The whole GitHub release body for one version and its built installer."""
    if installer.name != f"Dictate-Setup-{version}.exe":
        raise ValueError(f"{installer.name} is not the installer for {version}.")
    notes = notes_for_version(version, changelog)
    summary, heading, rest = notes.partition("### ")
    changes = heading + rest
    highlights = ""
    if changes.startswith("### Highlights"):
        highlights, heading, rest = changes.removeprefix("### Highlights").partition("### ")
        changes = heading + rest
    with installer.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    size = f"{installer.stat().st_size / 1e6:.0f} MB"
    parts = [summary.strip()] if summary.strip() else []
    parts += [
        "## Download",
        "| System | Type | File | Size |\n| --- | --- | --- | --- |\n"
        f"| Windows 11, 64-bit | Installer | [{installer.name}]"
        f"({REPO_URL}/releases/download/v{version}/{installer.name}) | {size} |",
        "Already have Dictate? Open **Settings > Updates**.",
    ]
    if highlights.strip():
        parts += ["## Highlights", highlights.strip()]
    if changes.strip():
        parts += ["## All changes", changes.strip()]
    parts += ["## Verify the download", f"SHA-256 for `{installer.name}`:", f"```text\n{digest}\n```"]
    versions = [match.group("version") for match in VERSION_HEADING.finditer(changelog.read_text(encoding="utf-8"))]
    older = versions[versions.index(version) + 1:]
    if older:
        span = f"v{older[0]}...v{version}"
        parts.append(f"**Full changelog:** [`{span}`]({REPO_URL}/compare/{span})")
    return "\n\n".join(parts)


def version_mismatches() -> list[str]:
    """Catch the version strings packaging requires to match version.py.

    version.py is the reference, so it is not itself listed -- comparing
    VERSION against VERSION could never report anything.
    """
    pyproject_version = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]
    installer_match = INSTALLER_VERSION.search(INSTALLER.read_text(encoding="utf-8"))
    installer_version = installer_match.group("version") if installer_match else "missing"
    sources = {"pyproject.toml": pyproject_version, "installer/dictate.iss": installer_version}
    return [f"{name} is {value!r}, expected {VERSION!r}" for name, value in sources.items() if value != VERSION]


def copy_to_clipboard(text: str) -> None:
    """Use Windows' built-in clipboard command; no dependency or account needed."""
    subprocess.run(["clip.exe"], input=text, text=True, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Write Dictate's GitHub release page from CHANGELOG.md.")
    parser.add_argument("--copy", action="store_true", help="also copy the page to the Windows clipboard")
    parser.add_argument("--installer", type=Path, default=INSTALLER.parent / "Output" / f"Dictate-Setup-{VERSION}.exe")
    args = parser.parse_args()

    mismatches = version_mismatches()
    if mismatches:
        print("Version strings are not aligned:", file=sys.stderr)
        print("\n".join(f"- {line}" for line in mismatches), file=sys.stderr)
        return 1
    try:
        page = release_page(VERSION, args.installer)
    except (OSError, ValueError) as exc:
        print(f"Release notes not ready: {exc}", file=sys.stderr)
        return 1
    if args.copy:
        try:
            copy_to_clipboard(page)
        except OSError as exc:
            print(f"Could not copy release notes: {exc}", file=sys.stderr)
            return 1
    print(page)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
