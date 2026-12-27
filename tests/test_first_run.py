"""First run, GPU setup and model loading: one regression test per fixed bug."""

from __future__ import annotations

import io
import itertools
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import config
import engine
import gpu_runtime
import hardware
import installed_host
import ui_shell

# The settings file must never be the person's real one (see test_features.py).
_SANDBOX = None
_REDIRECTS: list = []


def setUpModule() -> None:
    global _SANDBOX
    _SANDBOX = tempfile.TemporaryDirectory()
    folder = Path(_SANDBOX.name)
    _REDIRECTS.extend(
        [
            patch.object(config, "CONFIG_DIR", folder),
            patch.object(config, "CONFIG_PATH", folder / "settings.json"),
        ]
    )
    for redirect in _REDIRECTS:
        redirect.start()


def tearDownModule() -> None:
    for redirect in _REDIRECTS:
        redirect.stop()
    _REDIRECTS.clear()
    if _SANDBOX is not None:
        _SANDBOX.cleanup()


class FakeServer:
    has_client = True

    def __init__(self):
        self.sent = []

    def send(self, message):
        self.sent.append(message)


def channel():
    ch = ui_shell.ShellChannel()
    ch.server = FakeServer()
    return ch


def installed_app():
    """The real NativeApp that installed_host builds, with no window, mic or hotkeys."""
    import inject
    import main
    import ui_bridge

    class Base:
        def __init__(self):
            self.updater = None
            self._quitting = False

        def run(self):
            return self

    with (
        patch.object(main, "App", Base),
        patch.object(main, "wait_for_restart_parent", return_value=True),
        patch.object(main, "already_running", return_value=False),
        patch.object(inject, "_user32", return_value=Mock()),
        patch.object(inject, "preview_verify_target", getattr(inject, "preview_verify_target", None), create=True),
        patch.object(hardware, "_nvidia_gpu", hardware._nvidia_gpu),
        patch.object(ui_bridge, "winui_requested", ui_bridge.winui_requested),
        patch.object(ui_bridge, "find_ui_exe", ui_bridge.find_ui_exe),
        patch.object(ui_bridge, "launch_ui", ui_bridge.launch_ui),
    ):
        app = installed_host._run("test-pipe", False)
    app.settings = config.Settings()
    app.hotkeys = Mock()
    app.mic = Mock()
    app._shell = channel()
    app._busy = False
    app._dictation_active = False
    return app


def bare_engine(model: str, device: str = "cuda"):
    eng = engine.Engine(config.Settings(device=device, model_size=model))
    eng._stop.set()
    return eng


class SetupGpuCheckboxTests(unittest.TestCase):
    """Bug: setup wrote "device": "auto", which loaded as CPU."""

    def test_ticked_gpu_box_ends_on_gpu_when_the_files_are_there(self):
        import main

        config.CONFIG_PATH.write_text('{"device": "auto"}', encoding="utf-8")
        app = main.App.__new__(main.App)
        app.settings = config.load()
        app.engine = Mock()
        app._apply_settings = Mock()
        app._show_settings = Mock()
        dialog = Mock()
        dialog.exec.return_value = True
        dialog.input_device = ""

        with (
            patch.object(engine, "cuda_available", return_value=True),
            patch.object(gpu_runtime, "ready_for_cuda", return_value=True),
            patch.object(hardware, "probe", return_value=hardware.HardwareProfile("cpu", 8, "RTX", 12282)),
            patch.object(main, "FirstRunDialog", return_value=dialog),
            patch.object(main.config, "save") as save,
            patch.object(main.updater_mod, "mark_whats_new_seen"),
        ):
            app._show_first_run()

        self.assertEqual(save.call_args.args[0].device, "cuda")


class LaterStillHasAWayBackTests(unittest.TestCase):
    """Bug: after "Later" the talk key silently did nothing."""

    def test_talk_key_opens_the_welcome_popup_again(self):
        app = installed_app()
        app.settings.onboarding_complete = False
        app._prepare_setup = Mock()  # main.App's, which the bare base does not have

        app._start_listening()

        self.assertIn({"type": "show_onboarding"}, app._shell.server.sent)
        app.mic.start.assert_not_called()

    def test_tray_offers_finish_setup_until_setup_is_done(self):
        import main

        app = main.App.__new__(main.App)
        app.settings = config.Settings(onboarding_complete=False)
        app._shell = channel()
        app.engine = Mock()
        app._show_first_run = Mock()
        app._build_remote_tray()

        self.assertTrue(app.tray.snapshot().get("finish_setup"))
        app.tray.trigger("finish_setup")
        app._show_first_run.assert_called_once_with()


class GpuStepDownTests(unittest.TestCase):
    """Bug: a failed GPU load retried the same model on the CPU."""

    def load(self, factory, model="large-v3-turbo"):
        eng = bare_engine(model)
        with (
            patch.object(engine, "resolve_device", return_value="cuda"),
            patch.object(engine, "_register_cuda_dlls"),
            patch.object(eng, "_download_with_progress", return_value=None),
            patch("faster_whisper.WhisperModel", side_effect=factory),
        ):
            eng.ensure_loaded()
        return eng

    @staticmethod
    def working():
        model = Mock()
        model.transcribe.return_value = (iter(()), None)
        return model

    def test_a_model_that_will_not_load_steps_down_on_the_gpu(self):
        def factory(ref, device, **_kwargs):
            if ref == "large-v3-turbo" and device == "cuda":
                raise RuntimeError("CUDA out of memory")
            return self.working()

        eng = self.load(factory)

        self.assertEqual(eng._loaded_key, ("medium.en", "cuda"))

    def test_a_model_that_loads_but_cannot_transcribe_steps_down(self):
        def factory(ref, device, **_kwargs):
            model = self.working()
            if ref == "large-v3-turbo":
                model.transcribe.side_effect = RuntimeError("Library cublas64_12.dll is not found")
            return model

        eng = self.load(factory)

        self.assertEqual(eng._loaded_key, ("medium.en", "cuda"))

    def test_the_last_step_is_small_on_the_cpu(self):
        def factory(ref, device, **_kwargs):
            if device == "cuda":
                raise RuntimeError("CUDA out of memory")
            return self.working()

        eng = self.load(factory)

        self.assertEqual(eng._loaded_key, ("small.en", "cpu"))


class OneSteadyDownloadBarTests(unittest.TestCase):
    """Bug: the model download percentage jumped backwards."""

    def test_percentage_never_goes_backwards(self):
        import huggingface_hub

        files = [("config.json", 100), ("model.bin", 1000)]

        def fake_snapshot(repo_id, *, tqdm_class=None, local_files_only=False, dry_run=False, **_kwargs):
            if local_files_only:
                raise FileNotFoundError("not cached")
            if dry_run:
                return [Mock(file_size=size, will_download=True) for _name, size in files]
            # The same two byte bars huggingface_hub makes, whose totals grow
            # as each file is added.
            network = tqdm_class(desc="Downloading bytes", total=0, unit="B")
            written = tqdm_class(desc="Reconstructing (incomplete total...)", total=0, unit="B")
            for _name, size in files:
                network.total += size
                written.total += size
                for _ in range(10):
                    network.update(size // 10)
                    written.update(size // 20)
                    written.update(size // 20)
            return str(config.CONFIG_DIR)

        eng = bare_engine("small.en", "cpu")
        seen = []
        eng._on_state = lambda state, detail, progress=None: seen.append(progress)
        clock = itertools.count()
        with (
            patch.object(huggingface_hub, "snapshot_download", fake_snapshot),
            patch.object(engine.time, "monotonic", lambda: next(clock)),
        ):
            eng._download_with_progress("small.en", "cpu")

        fractions = [p for p in seen if p is not None]
        self.assertTrue(fractions)
        self.assertEqual(fractions, sorted(fractions))
        self.assertAlmostEqual(fractions[-1], 1.0)
        self.assertLess(fractions[0], 0.1)


class VerifiedGpuFilesTests(unittest.TestCase):
    """Bug: GPU files were whatever PyPI served newest, installed unchecked."""

    def test_a_download_that_does_not_match_the_pin_is_refused(self):
        def tampered(url, dest, on_progress=None):
            with zipfile.ZipFile(dest, "w") as wheel:
                for subdir in ("cublas", "cudnn", "cuda_nvrtc"):
                    wheel.writestr(f"nvidia/{subdir}/bin/fake.dll", b"not from NVIDIA")

        def pypi(*_args, **_kwargs):
            body = {"releases": {"9.0.0": [{"filename": "x-win_amd64.whl", "url": "https://example.invalid/x.whl", "size": 1}]}}
            response = io.BytesIO(json.dumps(body).encode())
            return response

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "nvidia"
            with (
                patch.object(sys, "frozen", True, create=True),
                patch.object(gpu_runtime, "runtime_dir", return_value=target),
                patch.object(gpu_runtime, "_download", tampered),
                patch("urllib.request.urlopen", pypi),
            ):
                installed = gpu_runtime.download_and_install()

            self.assertFalse(installed)
            self.assertFalse(target.exists())

    def test_the_app_the_installer_and_the_lock_file_name_the_same_file(self):
        script = (PROJECT_ROOT / "installer" / "download-gpu-runtime.ps1").read_text(encoding="utf-8")
        lock = (PROJECT_ROOT / "uv.lock").read_text(encoding="utf-8")
        for package, (version, url, digest, size) in gpu_runtime._PINNED_WHEELS.items():
            for value in (package, url, digest, str(size)):
                self.assertIn(value, script)
            self.assertIn(f'url = "{url}", hash = "sha256:{digest}", size = {size}', lock)
            self.assertIn(f"-{version}-", url)
        self.assertIn("Get-FileHash", script)
        self.assertLess(script.index("Get-FileHash"), script.index("ZipFile]::OpenRead"))


class ModelDefaultTests(unittest.TestCase):
    def test_default_by_total_video_memory_rounded_to_whole_gigabytes(self):
        cases = {
            (False, 0): ("cpu", "small.en"),
            (True, 12282): ("cuda", "large-v3-turbo"),
            (True, 8188): ("cuda", "large-v3-turbo"),
            (True, 6144): ("cuda", "medium.en"),
            (True, 4096): ("cuda", "medium.en"),
            (True, 3072): ("cuda", "small.en"),
            (True, 2048): ("cpu", "small.en"),
        }
        for (usable, vram), expected in cases.items():
            with self.subTest(vram=vram, usable=usable):
                self.assertEqual(hardware.default_setup(usable, vram), expected)

    def app(self, **settings):
        import main

        app = main.App.__new__(main.App)
        app.settings = config.Settings(onboarding_complete=True, **settings)
        app._apply_settings = lambda new: setattr(app, "settings", new)
        app.engine = Mock()
        return app

    def change(self, app, **changes):
        from dataclasses import replace

        with patch.object(hardware, "probe", return_value=hardware.HardwareProfile("cpu", 8, "RTX", 12282)):
            app._save_settings_from_ui(replace(app.settings, **changes))
        return app.settings

    def test_changing_processing_brings_that_devices_model(self):
        app = self.app()
        self.assertEqual(self.change(app, device="cuda").model_size, "large-v3-turbo")
        self.assertEqual(self.change(app, device="cpu").model_size, "small.en")

    def test_a_model_the_person_picked_stays_picked(self):
        app = self.app()
        self.assertTrue(self.change(app, model_size="medium.en").model_picked)
        self.assertEqual(self.change(app, device="cuda").model_size, "medium.en")

    def test_people_who_finished_setup_before_keep_their_model(self):
        config.CONFIG_PATH.write_text(
            json.dumps({"onboarding_complete": True, "model_size": "small.en", "device": "cpu"}),
            encoding="utf-8",
        )
        settings = config.load()
        self.assertTrue(settings.model_picked and settings.device_picked)


class OneTimeGpuOfferTests(unittest.TestCase):
    def app(self, **settings):
        import main

        app = main.App.__new__(main.App)
        app.settings = config.Settings(onboarding_complete=True, model_picked=True, **settings)
        app._apply_settings = lambda new: setattr(app, "settings", new)
        app.engine = Mock()
        return app

    def offer(self, app, answer=None):
        import engine

        with (
            patch.object(gpu_runtime, "is_installed", return_value=True),
            patch.object(engine, "cuda_available", return_value=True),
            patch.object(hardware, "probe", return_value=hardware.HardwareProfile("cpu", 8, "RTX", 12282)),
        ):
            due = app._gpu_offer_due()
            if answer is not None:
                app._answer_gpu_offer(answer)
        return due

    def test_nothing_changes_until_the_person_says_yes(self):
        app = self.app()
        self.assertTrue(self.offer(app))
        self.assertEqual(app.settings.device, "cpu")

    def test_yes_switches_processing_and_keeps_the_model_and_is_not_asked_again(self):
        app = self.app()
        self.offer(app, answer=True)
        self.assertEqual((app.settings.device, app.settings.model_size), ("cuda", "small.en"))
        app.settings.device = "cpu"
        self.assertFalse(self.offer(app))

    def test_no_stays_on_the_cpu_for_good(self):
        app = self.app()
        self.offer(app, answer=False)
        self.assertEqual(app.settings.device, "cpu")
        self.assertFalse(self.offer(app))


class FirstLoadIsWhatGetsSavedTests(unittest.TestCase):
    def app(self):
        import main

        app = main.App.__new__(main.App)
        app.settings = config.Settings(
            onboarding_complete=True, setup_unverified=True,
            device="cuda", model_size="large-v3-turbo",
        )
        app.engine = Mock()
        app._notify = Mock()
        return app

    def test_a_real_gpu_failure_at_setup_saves_the_model_that_works(self):
        app = self.app()
        app._on_engine_loaded(("medium.en", "cuda"), "Using Medium", True)
        self.assertEqual((app.settings.model_size, app.settings.setup_unverified), ("medium.en", False))
        app._notify.assert_called_once()

    def test_waiting_for_files_saves_nothing(self):
        app = self.app()
        app._on_engine_loaded(("small.en", "cpu"), "The GPU files are not ready.", False)
        self.assertEqual((app.settings.model_size, app.settings.setup_unverified), ("large-v3-turbo", True))

    def test_a_later_failure_is_temporary(self):
        app = self.app()
        app.settings.setup_unverified = False
        app._on_engine_loaded(("medium.en", "cuda"), "Using Medium", True)
        self.assertEqual(app.settings.model_size, "large-v3-turbo")

class DictateWithSmallWhileDownloadingTests(unittest.TestCase):
    def test_small_stands_in_until_the_big_model_has_arrived(self):
        release = threading.Event()
        fetched = []

        def predownload(size, on_bytes, **_kwargs):
            fetched.append(size)
            if size == "large-v3-turbo":
                release.wait(timeout=5)
            on_bytes(100, 100)
            return None

        model = Mock()
        model.transcribe.return_value = ([], None)
        statuses = []
        eng = bare_engine("large-v3-turbo")
        eng._on_fetch = lambda detail, progress: statuses.append(progress)
        with (
            patch.object(engine, "_predownload_with_progress", predownload),
            patch.object(engine, "_download_size", return_value=100),
            patch.object(engine, "resolve_device", return_value="cuda"),
            patch.object(engine, "_register_cuda_dlls"),
            patch("faster_whisper.WhisperModel", return_value=model),
            patch.object(eng, "preload") as preload,
        ):
            eng.fetch("large-v3-turbo")
            worker = eng._fetch_thread
            eng.ensure_loaded()
            self.assertEqual(eng._loaded_key, ("small.en", "cuda"))
            self.assertIn("still downloading", eng.fallback_note)
            release.set()
            worker.join(timeout=5)

        self.assertEqual(fetched[0], "small.en")
        self.assertFalse(eng.fetching)
        self.assertIsNone(eng._model)  # the stand-in made way
        preload.assert_called_once_with()
        fractions = [p for p in statuses if p is not None]
        self.assertEqual(fractions, sorted(fractions))


class LiveMicrophoneLevelTests(unittest.TestCase):
    def test_the_popup_meter_keeps_running_and_keeps_no_audio(self):
        app = installed_app()
        app.qt = None
        mic = Mock()
        mic._frames = [1, 2, 3]
        import numpy as np

        mic.latest_window.return_value = np.array([0.1, -0.75, 0.2], dtype=np.float32)
        app._test_capture = mic
        app._test_live = True
        app._test_peak = 0.0
        app._test_started = time.monotonic() - 30
        app._tick_mic_test()

        self.assertIs(app._test_capture, mic)
        self.assertEqual(mic._frames, [])
        self.assertEqual(app._shell.server.sent[-1]["type"], "mic_test_level")
        # the meter's red zone needs the loudest sample, not the averaged level
        self.assertAlmostEqual(app._shell.server.sent[-1]["peak"], 0.75, places=5)


if __name__ == "__main__":
    unittest.main()
