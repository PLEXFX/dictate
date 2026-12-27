"""Verified Dictate updater using official GitHub release assets.

The selected mode controls when checks and downloads start. A downloaded
installer is revalidated before apply. Compatible releases can apply on tray
Quit without restarting; the manual restart path still supports legacy builds.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from release_notes import visible_notes
from version import VERSION

REPO = "PLEXFX/dictate"
CHECK_INTERVAL_SECONDS = 4 * 60 * 60

# This is an identity pin, not a secret. Set it to Dictate's production
# certificate thumbprint once a signed release exists, and every update from
# then on is also checked against this specific signer. Empty means Dictate
# has no code-signing certificate yet: updates still require the exact
# PLEXFX/dictate release URL and a matching SHA-256 checksum -- read from
# GitHub's own per-asset digest, not a hand-published sidecar file (both
# always enforced below, never skipped) -- just not a signature -- a
# deliberate, requested trade-off so updates work today rather than the
# stronger guarantee a signed release would give. Revisit once signing is
# set up.
TRUSTED_SIGNER_THUMBPRINT = ""

# Status states, reported through last_status for a UI that polls reactively
# (settings_window.py's refresh_status(), mirroring engine.py's same pattern).
IDLE = "idle"
CHECKING = "checking"
UP_TO_DATE = "up_to_date"
AVAILABLE = "available"    # a newer release exists; nothing downloaded yet
DOWNLOADING = "downloading"
READY_TO_RESTART = "ready_to_restart"
VERIFYING = "verifying"
INSTALLING = "installing"
ERROR = "error"

# Deliberately NOT GitHub's /releases/latest endpoint: that endpoint only
# ever returns the newest release that is *not* flagged prerelease, and
# every Dictate release published so far -- including this one -- is a beta
# with the prerelease flag set. Against this repo, /releases/latest 404s
# every time, which looked to _fetch_latest_release like "offline" and made
# every update check since the first beta silently report "up to date."
# /releases (the list endpoint) includes prereleases, so this fetches that
# list and picks the entry with the numerically highest version itself,
# rather than trusting the list's order.
_API_RELEASES = f"https://api.github.com/repos/{REPO}/releases?per_page=10"
_RELEASE_PREFIX = f"/{REPO}/releases/download/"
_USER_AGENT = "dictate-updater"
_REQUEST_TIMEOUT = 10
_DOWNLOAD_CHUNK = 1 << 16  # 64 KiB
_MAX_RELEASE_NOTES_CHARS = 5000
# Accept both the older ``-beta.1`` spelling and the compact ``-beta1``
# spelling used by v1.4.1-beta1.  They represent the same prerelease rank;
# rejecting either format would make the updater silently skip a real release.
_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-[a-zA-Z]+\.?(\d+))?$")
_DIGEST_RE = re.compile(r"^sha256:([0-9a-fA-F]{64})$")


def parse_version(v: str) -> tuple[int, int, int, int, int]:
    """(major, minor, patch, is_final, prerelease_number).

    A final release always outranks any beta of the same major.minor.patch,
    and higher beta numbers outrank lower ones -- plain string/tuple compare
    of "beta.10" vs "beta.2" would sort the second one higher, which is wrong.
    Anything unparseable sorts lowest, so a malformed tag can never look
    newer than what's actually running.
    """
    v = v.strip().lstrip("vV")
    m = _VERSION_RE.fullmatch(v)
    if not m:
        return (0, 0, 0, 0, 0)
    major, minor, patch, pre = m.groups()
    if pre is None:
        return (int(major), int(minor), int(patch), 1, 0)
    return (int(major), int(minor), int(patch), 0, int(pre))


def is_newer(candidate: str, current: str) -> bool:
    return parse_version(candidate) > parse_version(current)


def _release_asset_url(asset: object) -> Optional[str]:
    """Accept only this repository's canonical GitHub release URL.

    GitHub can redirect this initial URL to its release-asset CDN.  The
    installer still has to pass the independent SHA-256 and signer checks.
    """
    if not isinstance(asset, dict):
        return None
    url = asset.get("browser_download_url")
    if not isinstance(url, str):
        return None
    parsed = urllib.parse.urlparse(url)
    if (
        parsed.scheme != "https"
        or parsed.netloc.casefold() != "github.com"
        or not parsed.path.startswith(_RELEASE_PREFIX)
    ):
        return None
    return url


def _asset_sha256(asset: object) -> Optional[str]:
    """The SHA-256 GitHub itself computed for an uploaded release asset.

    GitHub's Releases API returns a ``digest`` field (``sha256:<hex>``) for
    every asset automatically -- reading it here means only the installer
    itself needs to be uploaded, no hand-published ``.sha256`` sidecar file.
    """
    if not isinstance(asset, dict):
        return None
    digest = asset.get("digest")
    if not isinstance(digest, str):
        return None
    m = _DIGEST_RE.fullmatch(digest.strip())
    if not m:
        return None
    return m.group(1).casefold()


def _release_retry_until() -> float:
    try:
        return float((_app_data_dir() / "update-retry-at").read_text(encoding="ascii"))
    except (OSError, ValueError):
        return 0.0


def _save_release_retry(headers) -> None:
    from email.utils import parsedate_to_datetime

    now = time.time()
    retry = headers.get("Retry-After", "")
    try:
        delay = float(retry)
    except ValueError:
        try:
            delay = parsedate_to_datetime(retry).timestamp() - now
        except (TypeError, ValueError, OverflowError):
            try:
                delay = float(headers.get("X-RateLimit-Reset", "0")) - now
            except ValueError:
                delay = 0
    try:
        path = _app_data_dir() / "update-retry-at"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(now + min(86400, max(60, delay))), encoding="ascii")
    except OSError:
        pass


def _fetch_latest_release() -> Optional[dict]:
    """The latest GitHub release, or None on any failure -- offline, rate
    limited, malformed response, whatever. An update check must never be
    the thing that breaks a launch.
    """
    if time.time() < _release_retry_until():
        return None
    req = urllib.request.Request(
        _API_RELEASES,
        headers={"User-Agent": _USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=_REQUEST_TIMEOUT) as resp:
            releases = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            _save_release_retry(exc.headers)
        return None
    except Exception:
        return None

    if not isinstance(releases, list):
        return None

    # A release can be published before its installer asset finishes
    # uploading.  Do not let that incomplete newest release hide the latest
    # release that is already valid and safe to install.
    candidates = sorted(
        (
            entry
            for entry in releases
            if isinstance(entry, dict) and not entry.get("draft")
        ),
        key=lambda entry: parse_version(str(entry.get("tag_name", ""))),
        reverse=True,
    )
    for data in candidates:
        version = str(data.get("tag_name", "")).strip().lstrip("vV")
        if not _VERSION_RE.fullmatch(version):
            continue
        installer_name = f"Dictate-Setup-{version}.exe"
        assets = data.get("assets") or []
        by_name = {
            str(asset.get("name", "")): asset
            for asset in assets
            if isinstance(asset, dict)
        }
        installer = by_name.get(installer_name)
        installer_url = _release_asset_url(installer)
        installer_sha256 = _asset_sha256(installer)
        size = installer.get("size") if isinstance(installer, dict) else None
        if (
            installer_url is None
            or installer_sha256 is None
            or not isinstance(size, int)
            or size <= 0
        ):
            continue
        return {
            "version": version,
            "installer_url": installer_url,
            "installer_name": installer_name,
            "background_install": _release_asset_url(
                by_name.get(f"Dictate-Background-Install-v1-{version}-{installer_sha256}.txt")
            ) == f"https://github.com/{REPO}/releases/download/{data['tag_name']}/Dictate-Background-Install-v1-{version}-{installer_sha256}.txt",
            "idle_install": _release_asset_url(
                by_name.get(f"Dictate-Idle-Install-v1-{version}-{installer_sha256}.txt")
            ) == f"https://github.com/{REPO}/releases/download/{data['tag_name']}/Dictate-Idle-Install-v1-{version}-{installer_sha256}.txt",
            "installer_size": size,
            "installer_sha256": installer_sha256,
            "release_notes": notes_from_release(data.get("body")),
        }
    return None


def notes_from_release(body: object) -> str:
    """The changes from a GitHub release page. Cleaned before it is shortened,
    so a download table never uses up the room for real changes."""
    return visible_notes(str(body or ""))[:_MAX_RELEASE_NOTES_CHARS]


def _download(
    url: str, dest: Path, on_progress: Optional[Callable[[int, Optional[int]], None]]
) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=_REQUEST_TIMEOUT) as resp:
        total = resp.length  # None if the server didn't send Content-Length
        downloaded = 0
        with open(dest, "wb") as f:
            while True:
                chunk = resp.read(_DOWNLOAD_CHUNK)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if on_progress is not None:
                    on_progress(downloaded, total)


def _sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _verify_authenticode(path: Path, trusted_thumbprint: str) -> bool:
    """Use Windows trust validation *and* pin Dictate's signer identity."""
    expected = re.sub(r"\s+", "", trusted_thumbprint).upper()
    if not re.fullmatch(r"[0-9A-F]{40}", expected):
        return False
    script = (
        "$sig = Get-AuthenticodeSignature -LiteralPath $args[0]; "
        "$thumb = if ($sig.SignerCertificate) { "
        "$sig.SignerCertificate.Thumbprint.Replace(' ', '').ToUpperInvariant() } "
        "else { '' }; "
        "if ($sig.Status -eq 'Valid' -and $thumb -eq $args[1]) { 'trusted' }"
    )
    try:
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                script,
                str(path),
                expected,
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            # powershell.exe is a console app; without this, verifying every
            # downloaded update flashes a real console window open and closed
            # on top of Dictate's own windowed UI.
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and result.stdout.strip() == "trusted"


_DOWNLOAD_TEMP_PREFIX = "dictate-update-"
_SPLASH_TEMP_PREFIX = "dictate-update-splash-"
_FOREIGN_ICU = ("icuuc.dll", "icudt78.dll")
_SPLASH_STALE_AFTER_SECONDS = 10 * 60
_PENDING_METADATA_NAME = "pending-update.json"


def _app_data_dir() -> Path:
    return Path(os.environ.get("APPDATA", Path.home())) / "dictate"


def _pending_update_dir() -> Path:
    return _app_data_dir() / "pending-update"


def _pending_metadata_path() -> Path:
    return _pending_update_dir() / _PENDING_METADATA_NAME


def _clear_pending_update() -> None:
    """Remove only Dictate's dedicated staged-update directory."""
    shutil.rmtree(_pending_update_dir(), ignore_errors=True)


def _normalise_pending_info(data: object, current_version: str) -> Optional[dict]:
    """Validate persisted metadata without trusting it to choose a path."""
    if not isinstance(data, dict):
        return None
    version = data.get("version")
    name = data.get("installer_name")
    size = data.get("installer_size")
    digest = data.get("installer_sha256")
    notes = data.get("release_notes", "")
    if (
        not isinstance(version, str)
        or not is_newer(version, current_version)
        or not isinstance(name, str)
        or Path(name).name != name
        or not name.casefold().endswith(".exe")
        or not isinstance(size, int)
        or size <= 0
        or not isinstance(digest, str)
        or re.fullmatch(r"[0-9a-fA-F]{64}", digest) is None
        or not isinstance(notes, str)
    ):
        return None
    installer = _pending_update_dir() / name
    try:
        if not installer.is_file() or installer.stat().st_size != size:
            return None
    except OSError:
        return None
    return {
        "version": version,
        "installer_name": name,
        "installer_size": size,
        "installer_sha256": digest.casefold(),
        "release_notes": notes[:_MAX_RELEASE_NOTES_CHARS],
        "background_install": data.get("background_install") is True,
        "idle_install": data.get("idle_install") is True,
        "installer_path": installer,
    }


def _load_pending_update(current_version: str) -> Optional[dict]:
    path = _pending_metadata_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        if path.exists():
            _clear_pending_update()
        return None
    info = _normalise_pending_info(data, current_version)
    if info is None:
        _clear_pending_update()
    return info


def _persist_pending_update(info: dict, verified_installer: Path) -> dict:
    """Atomically publish a verified download as the one pending update."""
    pending_dir = _pending_update_dir()
    _clear_pending_update()
    pending_dir.mkdir(parents=True, exist_ok=True)
    installer = pending_dir / info["installer_name"]
    os.replace(verified_installer, installer)
    metadata = {
        "version": info["version"],
        "installer_name": info["installer_name"],
        "background_install": info.get("background_install") is True,
        "idle_install": info.get("idle_install") is True,
        "installer_size": info["installer_size"],
        "installer_sha256": info["installer_sha256"],
        "release_notes": str(info.get("release_notes") or "")[:_MAX_RELEASE_NOTES_CHARS],
    }
    tmp_metadata = pending_dir / f"{_PENDING_METADATA_NAME}.tmp"
    tmp_metadata.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    os.replace(tmp_metadata, _pending_metadata_path())
    metadata["installer_path"] = installer
    return metadata


def stage_update_splash(source_dir: Path) -> Optional[Path]:
    """Copy the installed splash out of the directory Setup will replace.

    Windows locks a running executable. Launching the splash directly from
    ``{app}/updater`` therefore makes Inno Setup fail when it reaches that
    same file. A complete temporary onedir copy keeps the progress window
    alive without holding any installed file open.
    """
    source_dir = Path(source_dir)
    source_exe = source_dir / "dictate-updater.exe"
    if not source_exe.is_file():
        return None
    root = Path(tempfile.mkdtemp(prefix=_SPLASH_TEMP_PREFIX))
    target_dir = root / "updater"
    try:
        # 1.4.2-beta1 shipped a foreign ICU in updater\_internal that QtCore
        # loads instead of Windows' own and then fails to import. An upgrade
        # can leave it behind, so never carry it into the running copy.
        shutil.copytree(
            source_dir, target_dir, ignore=shutil.ignore_patterns(*_FOREIGN_ICU)
        )
    except OSError:
        shutil.rmtree(root, ignore_errors=True)
        return None
    target_exe = target_dir / source_exe.name
    if not target_exe.is_file():
        shutil.rmtree(root, ignore_errors=True)
        return None
    return target_exe


def cleanup_stale_downloads() -> None:
    """Remove temp folders a past update download left behind.

    ``_download_and_verify`` only deletes its own ``dictate-update-*`` temp
    dir when verification fails -- a *successful* update hands the ~1 GB
    installer off to a detached process and quits immediately after, and
    never comes back to clean up its own download. Left alone, every
    applied update leaves another full installer sitting in %TEMP% forever.

    Installer downloads can be swept at startup. Temporary splash copies are
    different: the newly updated app starts while its splash is still alive,
    so recent copies stay in place and are retired by a later launch.
    """
    base = Path(tempfile.gettempdir())
    try:
        candidates = list(base.glob(f"{_DOWNLOAD_TEMP_PREFIX}*"))
    except OSError:
        return
    for folder in candidates:
        if folder.name.startswith(_SPLASH_TEMP_PREFIX):
            # The newly updated app starts while its temporary splash is
            # still waiting for the What's New window. Leave recent copies
            # alone; a later launch safely retires them.
            try:
                if time.time() - folder.stat().st_mtime < _SPLASH_STALE_AFTER_SECONDS:
                    continue
            except OSError:
                continue
        shutil.rmtree(folder, ignore_errors=True)


def _update_notice_path() -> Path:
    return _app_data_dir() / "update-notice.json"


def _write_update_notice(version: str, notes: str, *, quiet: bool = False) -> None:
    """Persist public release notes across the updater-triggered restart."""
    path = _update_notice_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"version": version, "notes": notes[:_MAX_RELEASE_NOTES_CHARS], "quiet": quiet}),
            encoding="utf-8",
        )
    except OSError:
        # The notification is optional; a verified update must still work.
        pass


def quiet_update_notice(version: str) -> tuple[Optional[str], bool]:
    """Version-bound notes and whether the status-only bar has said it already."""
    try:
        data = json.loads(_update_notice_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, False
    if not isinstance(data, dict) or data.get("version") != version or not data.get("quiet"):
        return None, False
    notes = data.get("notes")
    return notes if isinstance(notes, str) else "", data.get("bar_seen") is True


def mark_quiet_update_bar_seen(version: str) -> None:
    path = _update_notice_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("version") == version and data.get("quiet"):
            data["bar_seen"] = True
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, path)
    except (OSError, json.JSONDecodeError):
        pass


def consume_update_notice(version: str) -> Optional[str]:
    """Return and clear the update notice only for the version now running."""
    path = _update_notice_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or data.get("version") != version:
        return None
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return None
    notes = data.get("notes")
    return notes if isinstance(notes, str) else ""


def _whats_new_seen_path() -> Path:
    return _app_data_dir() / "whats-new-seen.json"


def whats_new_is_unseen(version: str) -> bool:
    """Whether this installed version has completed its What's New view."""
    try:
        data = json.loads(_whats_new_seen_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return True
    return not isinstance(data, dict) or data.get("version") != version


def mark_whats_new_seen(version: str) -> None:
    """Persist only the public version string after the window is visible."""
    path = _whats_new_seen_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_suffix(".tmp")
        temp_path.write_text(json.dumps({"version": version}), encoding="utf-8")
        os.replace(temp_path, path)
    except OSError:
        # Missing this marker only means the window may appear again.
        pass


class Updater:
    """Owns update checks, verified staging, and the installer handoff."""

    _mode: Optional[str] = None
    _pending: Optional[dict] = None
    _available: Optional[dict] = None

    def __init__(
        self,
        on_available: Optional[Callable[[str, str], None]] = None,
        on_prepare_installing: Optional[Callable[[], None]] = None,
        on_installing: Optional[Callable[[str, int], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        on_up_to_date: Optional[Callable[[], None]] = None,
        on_status_change: Optional[Callable[[], None]] = None,
        current_version: str = VERSION,
        check_interval: float = CHECK_INTERVAL_SECONDS,
        trusted_signer_thumbprint: str = TRUSTED_SIGNER_THUMBPRINT,
        enabled: bool = True,
        mode: Optional[str] = None,
    ):
        self._on_available = on_available or (lambda version, notes: None)
        self._on_prepare_installing = on_prepare_installing or (lambda: None)
        self._on_installing = on_installing or (lambda version, installer_pid: None)
        self._on_error = on_error or (lambda message: None)
        self._on_up_to_date = on_up_to_date or (lambda: None)
        self._on_status_change = on_status_change or (lambda: None)
        self._current_version = current_version
        self._check_interval = check_interval
        self._idle_invalid_digest: Optional[str] = None
        self._trusted_signer_thumbprint = trusted_signer_thumbprint
        self._mode = mode
        self._enabled = enabled and mode != "off"
        self.background_transfer = False
        self._status_state = IDLE
        self._status_detail = ""
        self._status_progress: Optional[float] = None
        self._last_checked_at: Optional[float] = None
        self._revert_timer: Optional[threading.Timer] = None
        self._stop = threading.Event()
        self._busy = threading.Lock()
        # Set once check_now() finds something newer, cleared the instant
        # start_update() picks it up.
        self._available: Optional[dict] = None
        self._pending = _load_pending_update(current_version)
        if self._pending is not None:
            self._status_state = READY_TO_RESTART
            self._status_detail = (
                f"Update {self._pending['version']} is verified and ready to restart"
            )
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    @property
    def last_status(self) -> tuple[str, str, Optional[float]]:
        """The most recent (state, detail, progress) triple, for a UI that
        polls reactively rather than wiring its own signal to every status
        change. Mirrors engine.Engine.last_status's exact shape -- progress
        is a 0..1 fraction while DOWNLOADING, None otherwise -- so
        settings_window.py can drive one progress-bar widget from either
        source without a separate case for each.
        """
        return (self._status_state, self._status_detail, self._status_progress)

    @property
    def last_checked_at(self) -> Optional[float]:
        """Local timestamp for the most recently completed release check."""
        return self._last_checked_at

    def _set_status(
        self,
        state: str,
        detail: str = "",
        *,
        progress: Optional[float] = None,
        revert_after: Optional[float] = None,
    ) -> None:
        """Update status and notify. ``revert_after`` schedules a return to
        the stable idle/ready state that many seconds later -- used for one-shot confirmations
        (UP_TO_DATE, ERROR) so a UI polling reactively (settings_window.py's
        refresh_status()) gets a real window to observe and display the
        state before it clears itself, without either side needing to track
        "have I already shown this" -- reverting the source state is simpler
        and race-free against Qt's async signal delivery than trying to
        debounce on the display side. AVAILABLE/DOWNLOADING/READY_TO_RESTART/
        VERIFYING/INSTALLING never
        pass one: each is superseded by the next real state in the pipeline
        rather than reverting to IDLE on its own.
        """
        if self._revert_timer is not None:
            self._revert_timer.cancel()
            self._revert_timer = None
        self._status_state = state
        self._status_detail = detail
        self._status_progress = progress
        self._on_status_change()
        if revert_after is not None:
            self._revert_timer = threading.Timer(revert_after, self._revert_to_idle)
            self._revert_timer.daemon = True
            self._revert_timer.start()

    def _revert_to_idle(self) -> None:
        if self._pending is not None:
            self._status_state = READY_TO_RESTART
            self._status_detail = (
                f"Update {self._pending['version']} is verified and ready to restart"
            )
        else:
            self._status_state = IDLE
            self._status_detail = ""
        self._status_progress = None
        self._on_status_change()

    def _loop(self) -> None:
        self.check_now(refresh_pending=self._mode in ("automatic", "download"))
        while not self._stop.wait(self._check_interval):
            self.check_now()

    def set_enabled(self, enabled: bool) -> None:
        """Turn the background cadence and manual checks on or off live.

        Settings-driven: main.py calls this from _apply_settings whenever
        auto_update_enabled changes, so a toggle flips behavior immediately
        rather than waiting for the next check_interval or app restart.
        Re-enabling kicks an immediate check, mirroring what a fresh
        Updater does on construction.
        """
        was_enabled = self._enabled
        self._enabled = enabled
        if enabled and not was_enabled and self._mode != "manual":
            self.check_now()

    def set_mode(self, mode: str) -> None:
        previous = self._mode
        self._mode = mode
        was_enabled = self._enabled
        self.set_enabled(mode != "off")
        if was_enabled and previous != mode and mode in ("automatic", "download"):
            if self._available is not None:
                self.start_update(background=True)
            else:
                self.check_now()

    def check_now(self, *, silent: bool = True, refresh_pending: bool = False) -> bool:
        """Kick off a check in the background, staging in download modes.

        A no-op while checks are turned off in Settings, while a check is
        already running, while a download/install is already running (both
        hold the same _busy lock a check needs), or once a release is
        already AVAILABLE and waiting on start_update() -- re-checking then
        would just refetch the same answer and risk clobbering the pending
        state. ``silent`` suppresses the "you're already up to date"
        notification for the automatic background cadence -- only a
        manually triggered check should ever say that out loud.

        Returns whether a check actually started. A caller that offered the
        person a button needs to know, because every no-op above is a click
        that produced no visible response at all otherwise. A *non-silent*
        no-op also re-announces the state that made it a no-op, so the answer
        the person already has is put back in front of them rather than the
        click appearing to do nothing.
        """
        if not self._enabled or (silent and self._mode == "manual"):
            return False
        if self._available is not None:
            if not silent:
                self._set_status(
                    AVAILABLE, f"Update {self._available['version']} is available"
                )
                self._on_available(
                    self._available["version"], self._available["release_notes"]
                )
            return False
        if self._pending is not None and not refresh_pending:
            if not silent:
                self._set_status(
                    READY_TO_RESTART,
                    f"Update {self._pending['version']} is verified and ready to restart",
                )
            return False
        if not self._busy.acquire(blocking=False):
            return False
        try:
            threading.Thread(target=self._check, args=(silent,), daemon=True).start()
        except Exception as exc:
            # Releasing here matters: _check owns the release once it runs, so
            # a thread that never starts would strand the lock and quietly
            # disable every future check and download for this session.
            # Swallowed rather than raised because _loop() calls this too, and
            # an exception there would end the background cadence for good.
            self._busy.release()
            print(f"[dictate] could not start update check: {exc}")
            return False
        return True

    def _check(self, silent: bool) -> None:
        # CHECKING/UP_TO_DATE stay behind `not silent` -- the automatic 24h
        # cadence finding nothing new shouldn't flash "Checking..." at a user
        # who never asked to see it. AVAILABLE always reports regardless:
        # it is the one thing this module is never allowed to act on by
        # itself, so the person has to be told about it to ever see it.
        try:
            if not silent:
                self._set_status(CHECKING, "Checking for updates…")
            info = _fetch_latest_release()
            if info is None:
                if not silent:
                    message = "Couldn't check for updates. Check your connection and try again."
                    self._set_status(ERROR, message, revert_after=8.0)
                    self._on_error(message)
                return
            self._last_checked_at = time.time()
            if self._pending is not None and not is_newer(info["version"], self._pending["version"]):
                return
            if not is_newer(info["version"], self._current_version):
                if not silent:
                    self._set_status(
                        UP_TO_DATE, "You're on the latest version", revert_after=3.0
                    )
                    self._on_up_to_date()
                return
            if not self._enabled:
                return
            self._available = info
            print(f"[dictate] update {info['version']} available")
            self._set_status(AVAILABLE, f"Update {info['version']} is available")
            self._on_available(info["version"], info["release_notes"])
        finally:
            self._busy.release()
            # Fires even for a silent check that changed no status. A UI that
            # disabled its own button on click needs one signal to re-enable
            # it; without this, a click landing while the background cadence
            # held the lock left the button reading "Checking…" forever.
            self._on_status_change()
            if self._mode in ("automatic", "download") and self._available is not None:
                self.start_update(background=True)

    def start_update(self, *, background: bool = False) -> bool:
        """Download, verify, and stage the currently available release.

        Returns False as a harmless no-op if there is nothing available or
        a download is already running, so a duplicate click (the bar toast
        and the Settings button both wired to the same Updater) can't start
        two overlapping downloads.
        """
        info = self._available
        if not self._enabled or info is None or not self._busy.acquire(blocking=False):
            return False
        self.background_transfer = background
        self._available = None
        if not self._start_worker(self._download_and_prepare, info):
            self._available = info
            return False
        return True

    def restart_to_install(self) -> bool:
        """Revalidate and launch the staged installer after an explicit click."""
        info = self._pending
        if not self._enabled or info is None or not self._busy.acquire(blocking=False):
            return False
        self.background_transfer = False
        self._set_status(VERIFYING, "Verifying the downloaded update…")
        return self._start_worker(self._verify_and_install, info)

    def _start_worker(self, target: Callable[[dict], None], info: dict) -> bool:
        """Run one pipeline step on its own thread, owning the _busy handoff.

        Each worker releases ``_busy`` in its own ``finally``, so a thread that
        never starts would strand the lock and silently kill every future
        check, download, and restart for the life of the process.
        """
        try:
            threading.Thread(target=target, args=(info,), daemon=True).start()
        except Exception as exc:
            self._busy.release()
            self._fail("The update could not be started")
            print(f"[dictate] could not start update worker: {exc}")
            return False
        return True

    def _fail(self, message: str) -> None:
        print(f"[dictate] update rejected: {message}")
        # Always visible, unlike a background check's silent failures --
        # start_update() only ever runs from an explicit click, so there is
        # always someone waiting to hear whether it worked.
        self._set_status(ERROR, message, revert_after=8.0)
        if not self.background_transfer:
            self._on_error(message)

    def _download_and_prepare(self, info: dict) -> None:
        try:
            expected_hash = info.get("installer_sha256")
            if expected_hash is None:
                self._fail("Update integrity information is missing")
                return

            tmp_dir = Path(tempfile.mkdtemp(prefix=_DOWNLOAD_TEMP_PREFIX))
            dest = tmp_dir / info["installer_name"]

            last_frac = 0.0
            last_emit = time.monotonic()

            def on_progress(n: int, total: Optional[int]) -> None:
                nonlocal last_frac, last_emit
                if self.background_transfer and self._mode not in ("automatic", "download"):
                    raise ValueError("automatic download was turned off")
                if not total:
                    return
                frac = min(1.0, n / total)
                now = time.monotonic()
                if frac < 1.0 and frac - last_frac < 0.01 and now - last_emit < 0.1:
                    return
                last_frac, last_emit = frac, now
                pct = int(frac * 100)
                self._set_status(
                    DOWNLOADING,
                    f"Downloading update {info['version']} · {pct}%",
                    progress=frac,
                )

            try:
                _download(info["installer_url"], dest, on_progress)
                if dest.stat().st_size != info["installer_size"]:
                    raise ValueError("download size did not match the release")
                if _sha256(dest) != expected_hash:
                    raise ValueError("download hash did not match the release")
                # No cert configured yet -- see TRUSTED_SIGNER_THUMBPRINT's
                # comment. Once one is, every update is also checked against
                # that signer.
                if self._trusted_signer_thumbprint and not _verify_authenticode(
                    dest, self._trusted_signer_thumbprint
                ):
                    raise ValueError("installer signer did not match Dictate")
            except Exception as exc:
                dest.unlink(missing_ok=True)
                try:
                    tmp_dir.rmdir()
                except OSError:
                    pass
                self._fail("The update could not be verified")
                print(f"[dictate] update verification detail: {exc}")
                return

            try:
                if self.background_transfer and self._mode not in ("automatic", "download"):
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                    return
                self._pending = _persist_pending_update(info, dest)
            except OSError as exc:
                self._fail("The verified update could not be saved")
                print(f"[dictate] could not stage verified installer: {exc}")
                return
            shutil.rmtree(tmp_dir, ignore_errors=True)
            print(f"[dictate] update {info['version']} verified and ready to restart")
            self._set_status(
                READY_TO_RESTART,
                f"Update {info['version']} is verified and ready to restart",
            )
        finally:
            self._busy.release()

    def _verify_and_install(self, info: dict) -> None:
        try:
            dest = Path(info["installer_path"])
            try:
                if dest.parent.resolve() != _pending_update_dir().resolve():
                    raise ValueError("installer path left the pending-update directory")
                if dest.stat().st_size != info["installer_size"]:
                    raise ValueError("staged installer size changed")
                if _sha256(dest) != info["installer_sha256"]:
                    raise ValueError("staged installer hash changed")
                if self._trusted_signer_thumbprint and not _verify_authenticode(
                    dest, self._trusted_signer_thumbprint
                ):
                    raise ValueError("installer signer did not match Dictate")
            except Exception as exc:
                self._pending = None
                _clear_pending_update()
                self._fail("The downloaded update could not be verified")
                print(f"[dictate] pending update verification detail: {exc}")
                return

            # This must finish before Setup starts. The progress helper is an
            # onedir app, and launching its installed exe would lock the exact
            # file the installer is about to replace (Windows error code 5).
            # A missing splash is cosmetic; the verified update still runs.
            try:
                self._on_prepare_installing()
            except Exception as exc:
                print(f"[dictate] could not prepare update splash: {exc}")
            _write_update_notice(info["version"], info["release_notes"])
            try:
                installer_process = subprocess.Popen(
                    [str(dest), "/SP-", "/VERYSILENT", "/NORESTART"]
                )
            except OSError as exc:
                self._fail("The update downloaded but could not be started")
                print(f"[dictate] could not start verified installer: {exc}")
                return

            print(f"[dictate] update {info['version']} installing (pid {installer_process.pid})")
            # Does not auto-revert: main.py's on_installing quits the app
            # right after this, so there is no later moment to revert from.
            self._set_status(INSTALLING, "Restarting Dictate to install the update…")
            # The pid lets main.py's update-progress splash watch this exact
            # installer process (see update_splash.py) instead of guessing.
            self._on_installing(info["version"], installer_process.pid)
        finally:
            self._busy.release()

    def apply_after_quit(self) -> bool:
        """An explicit Quit never relaunches Dictate."""
        return self._launch_background_install()

    def apply_while_idle(self, safe_to_exit: Callable[[], bool]) -> bool:
        """Restart only via a release that explicitly supports idle replacement."""
        if not self.applies_while_idle or not safe_to_exit():
            return False
        return self._launch_background_install(safe_to_exit)

    @property
    def applies_while_idle(self) -> bool:
        return bool(self.applies_on_quit and self._pending.get("idle_install")
                    and self._idle_invalid_digest != self._pending.get("installer_sha256")
                    and not self._idle_attempt_path().exists())

    @staticmethod
    def _idle_attempt_path() -> Path:
        # A failed install must not cycle the tray process every time it opens.
        # A different downloadable package gets a new pending directory.
        return _pending_update_dir() / "idle-install-attempt"

    def _launch_background_install(self, idle_guard: Optional[Callable[[], bool]] = None) -> bool:
        info = self._pending
        if (self._mode != "automatic" or not self._enabled or not info
                or not info.get("background_install") or not self._busy.acquire(False)):
            return False
        attempt = None
        try:
            dest = Path(info["installer_path"])
            if (dest.parent.resolve() != _pending_update_dir().resolve()
                    or dest.stat().st_size != info["installer_size"]
                    or _sha256(dest) != info["installer_sha256"]):
                if idle_guard is not None:
                    self._idle_invalid_digest = info["installer_sha256"]
                return False
            if self._trusted_signer_thumbprint and not _verify_authenticode(
                dest, self._trusted_signer_thumbprint
            ):
                if idle_guard is not None:
                    self._idle_invalid_digest = info["installer_sha256"]
                return False
            flags = [str(dest), "/DICTATEBACKGROUND", "/SP-", "/VERYSILENT",
                     "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCLOSEAPPLICATIONS",
                     "/NORESTARTAPPLICATIONS"]
            if idle_guard is not None:
                if not info.get("idle_install") or not idle_guard():
                    return False
                path = self._idle_attempt_path()
                with path.open("x", encoding="ascii") as handle:
                    attempt = path
                    handle.write(info["installer_sha256"])
                flags.append("/DICTATEIDLE")
            _write_update_notice(info["version"], info["release_notes"], quiet=True)
            if idle_guard is not None and not idle_guard():
                attempt.unlink(missing_ok=True)
                return False
            subprocess.Popen(flags, creationflags=subprocess.CREATE_NO_WINDOW)
            return True
        except OSError as exc:
            print(f"[dictate] could not apply verified background update: {exc}")
            return False
        finally:
            self._busy.release()

    @property
    def applies_on_quit(self) -> bool:
        return bool(self._mode == "automatic" and self._enabled and self._pending
                    and self._pending.get("background_install"))

    def shutdown(self) -> None:
        self._stop.set()
        if self._revert_timer is not None:
            self._revert_timer.cancel()
