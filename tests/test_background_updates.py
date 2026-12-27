import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import config
import installed_host
import updater


class BackgroundUpdateTests(unittest.TestCase):
    def make_updater(self, mode):
        with patch.object(threading.Thread, "start"), patch.object(updater, "_load_pending_update", return_value=None):
            return updater.Updater(mode=mode)

    def test_new_install_default_and_old_choices(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(config, "CONFIG_PATH", Path(folder) / "settings.json"):
            self.assertEqual(config.load().update_mode, "automatic")
            for enabled, mode in [(True, "manual"), (False, "off")]:
                config.CONFIG_PATH.write_text(json.dumps({"auto_update_enabled": enabled}))
                self.assertEqual(config.load().update_mode, mode)

    def test_off_blocks_even_manual_and_manual_blocks_automatic(self):
        off = self.make_updater("off")
        self.assertFalse(off.check_now(silent=False))
        self.assertFalse(off.start_update())
        self.assertFalse(off.restart_to_install())
        manual = self.make_updater("manual")
        self.assertFalse(manual.check_now())
        with patch.object(threading.Thread, "start"):
            self.assertTrue(manual.check_now(silent=False))

    def test_download_modes_begin_staging_automatically(self):
        release = {"version": "99.0.0", "release_notes": ""}
        for mode in ("automatic", "download", "manual"):
            u = self.make_updater(mode)
            u._busy.acquire()
            with patch.object(updater, "_fetch_latest_release", return_value=release), patch.object(u, "start_update") as start:
                u._check(mode != "manual")
            self.assertFalse(u._busy.locked())
            if mode == "manual":
                start.assert_not_called()
            else:
                start.assert_called_once_with(background=True)

    def test_quit_revalidates_and_never_relaunches_without_capability(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            dest = root / "setup.exe"
            dest.write_bytes(b"fixture")
            info = {"version":"99.0.0", "release_notes":"Fixture", "installer_path":dest,
                    "installer_size":7, "installer_sha256":hashlib.sha256(b"fixture").hexdigest(),
                    "background_install": True}
            for mode in ("automatic", "download", "manual", "off"):
                u = self.make_updater(mode)
                u._pending = dict(info)
                with patch.object(updater, "_pending_update_dir", return_value=root), patch.object(updater, "_write_update_notice"), patch.object(updater.subprocess, "Popen") as run:
                    self.assertEqual(u.apply_after_quit(), mode == "automatic")
                    if mode == "automatic":
                        args = run.call_args.args[0]
                        self.assertIn("/DICTATEBACKGROUND", args)
                        self.assertIn("/NORESTARTAPPLICATIONS", args)
                        run.reset_mock()
                        u._pending["background_install"] = False
                        self.assertFalse(u.apply_after_quit())
                        u._pending["background_install"] = True
                        dest.write_bytes(b"corrupt")
                        self.assertFalse(u.apply_after_quit())
                        dest.write_bytes(b"fixture")
                    run.assert_not_called()


    def test_capability_marker_must_match_installer_digest_and_tag(self):
        digest = "1" * 64
        tag = "v99.0.0"
        root = f"https://github.com/{updater.REPO}/releases/download/{tag}/"
        exe = "Dictate-Setup-99.0.0.exe"
        marker = f"Dictate-Background-Install-v1-99.0.0-{digest}.txt"
        installer = {"name": exe, "browser_download_url": root + exe,
                     "digest": f"sha256:{digest}", "size": 123}
        for url, expected in [(root + marker, True), (root.replace(tag, "v98.0.0") + marker, False)]:
            assets = [installer, {"name": marker, "browser_download_url": url}]
            response = io.BytesIO(json.dumps([{"tag_name": tag, "assets": assets}]).encode())
            with patch.object(updater, "_release_retry_until", return_value=0), patch.object(updater.urllib.request, "urlopen", return_value=response):
                self.assertIs(updater._fetch_latest_release()["background_install"], expected)

    def test_retry_after_survives_new_process_and_skips_network(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(updater, "_app_data_dir", return_value=Path(folder)):
            with patch.object(updater.time, "time", return_value=1000):
                updater._save_release_retry({"Retry-After": "500"})
                self.assertEqual(updater._release_retry_until(), 1500)
            with patch.object(updater.time, "time", return_value=1100), patch.object(updater.urllib.request, "urlopen") as request:
                self.assertIsNone(updater._fetch_latest_release())
                request.assert_not_called()


    def test_status_only_bar_and_window_notice_have_separate_lifetimes(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(updater, "_app_data_dir", return_value=Path(folder)):
            updater._write_update_notice("99.0.0", "Exact notes", quiet=True)
            self.assertEqual(updater.quiet_update_notice("98.0.0"), (None, False))
            self.assertEqual(updater.quiet_update_notice("99.0.0"), ("Exact notes", False))
            updater.mark_quiet_update_bar_seen("99.0.0")
            self.assertEqual(updater.quiet_update_notice("99.0.0"), ("Exact notes", True))
            self.assertEqual(updater.consume_update_notice("99.0.0"), "Exact notes")
            self.assertEqual(updater.quiet_update_notice("99.0.0"), (None, False))


    def test_idle_apply_rechecks_activity_and_uses_separate_intent_once(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            dest = root / "setup.exe"
            dest.write_bytes(b"fixture")
            info = {"version": "99.0.0", "release_notes": "Fixture", "installer_path": dest,
                    "installer_size": 7, "installer_sha256": hashlib.sha256(b"fixture").hexdigest(),
                    "background_install": True, "idle_install": True}
            with patch.object(updater, "_pending_update_dir", return_value=root), patch.object(updater, "_write_update_notice"), patch.object(updater.subprocess, "Popen") as run:
                for mode in ("download", "manual", "off"):
                    u = self.make_updater(mode)
                    u._pending = dict(info)
                    self.assertFalse(u.apply_while_idle(lambda: True))
                u = self.make_updater("automatic")
                self.assertFalse(u.apply_while_idle(lambda: True))
                u._pending = dict(info, idle_install=False)
                self.assertFalse(u.apply_while_idle(lambda: True))
                u._pending = info
                dest.write_bytes(b"corrupt")
                self.assertFalse(u.apply_while_idle(lambda: True))
                dest.write_bytes(b"fixture")
                self.assertFalse(u.applies_while_idle)
                u = self.make_updater("automatic")
                u._pending = dict(info)
                self.assertFalse(u.apply_while_idle(Mock(side_effect=[True, True, False])))
                self.assertFalse(u._idle_attempt_path().exists())
                run.assert_not_called()
                self.assertTrue(u.apply_while_idle(lambda: True))
                self.assertIn("/DICTATEIDLE", run.call_args.args[0])
                self.assertIn("/DICTATEBACKGROUND", run.call_args.args[0])
                self.assertFalse(u.apply_while_idle(lambda: True))
                self.assertTrue(u.apply_after_quit())
                self.assertNotIn("/DICTATEIDLE", run.call_args.args[0])

    def test_idle_requires_windows_input_and_quiet_dictate(self):
        app = SimpleNamespace(
            _quitting=False, _native_settings_open=False, _settings_pending=False,
            settings=SimpleNamespace(onboarding_complete=True),
            _shell=SimpleNamespace(connected=True), _dictation_active=False, _busy=False,
            _test_capture=None, _ptt_preload_pending=False, _startup_preload_pending=False,
            _reload_pending=False, _clipboard_restore=None,
            engine=SimpleNamespace(gpu_status=(False, None), last_status=("ready", "", None)),
            hotkeys=SimpleNamespace(active_for_idle_update=lambda: False),
        )
        for seconds, expected in ((None, False), (0, False), (599, False), (600, True)):
            with patch.object(installed_host, "_windows_idle_seconds", return_value=seconds):
                self.assertEqual(installed_host._can_idle_update(app), expected)
        with patch.object(installed_host, "_windows_idle_seconds", return_value=610):
            for attr, blocked in (("_native_settings_open", True), ("_native_settings_open", None),
                                  ("_dictation_active", True), ("_busy", True),
                                  ("_test_capture", object()), ("_ptt_preload_pending", True),
                                  ("_reload_pending", True), ("_clipboard_restore", object()),
                                  ("_quitting", True)):
                old = getattr(app, attr)
                setattr(app, attr, blocked)
                self.assertFalse(installed_host._can_idle_update(app), attr)
                setattr(app, attr, old)
            with patch.object(app.hotkeys, "active_for_idle_update", return_value=True):
                self.assertFalse(installed_host._can_idle_update(app))
            app.engine.last_status = ("transcribing", "", None)
            self.assertFalse(installed_host._can_idle_update(app))

    def test_idle_release_marker_must_be_exact_and_bound_to_package(self):
        digest = "1" * 64
        tag = "v99.0.0"
        base = f"https://github.com/{updater.REPO}/releases/download/{tag}/"
        exe = "Dictate-Setup-99.0.0.exe"
        marker = f"Dictate-Idle-Install-v1-99.0.0-{digest}.txt"
        installer = {"name": exe, "browser_download_url": base + exe,
                     "digest": f"sha256:{digest}", "size": 123}
        for url, expected in ((base + marker, True), (base.replace(tag, "v98.0.0") + marker, False)):
            assets = [installer, {"name": marker, "browser_download_url": url}]
            response = io.BytesIO(json.dumps([{"tag_name": tag, "assets": assets}]).encode())
            with patch.object(updater, "_release_retry_until", return_value=0), patch.object(updater.urllib.request, "urlopen", return_value=response):
                self.assertIs(updater._fetch_latest_release()["idle_install"], expected)
