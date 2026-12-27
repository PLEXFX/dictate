"""Isolated full Dictate host. Run only from the WinUI CPython thread."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import sys
import threading
import time
import traceback
from dataclasses import replace

_TALK_KEY = "f9"
_SETTINGS_KEY = "ctrl+alt+shift+f11"


def validated_environment():
    if os.environ.get("DICTATE_FULL_ONE_PROCESS") != "1":
        raise RuntimeError("Use the isolated one-process launcher.")
    root = Path(__file__).resolve().parent
    data = Path(os.environ["DICTATE_FULL_DATA"]).resolve()
    if data == root or not data.is_relative_to(root):
        raise RuntimeError("Preview data must be a subfolder of its scratch build.")
    pipe = os.environ["DICTATE_FULL_PIPE"]
    if not re.fullmatch(r"dictate-full-[A-Za-z0-9-]{8,100}", pipe):
        raise RuntimeError("Invalid isolated pipe name.")
    return root, data, pipe


def _nvidia_gpu():
    """Read NVML in process; unlike nvidia-smi, this starts no helper."""
    class Memory(ctypes.Structure):
        _fields_ = [(k, ctypes.c_ulonglong) for k in ("total", "free", "used")]
    try:
        nvml = ctypes.WinDLL("nvml.dll")
        if nvml.nvmlInit_v2() != 0:
            return "", 0
    except (OSError, AttributeError):
        return "", 0
    try:
        handle = ctypes.c_void_p()
        name = ctypes.create_string_buffer(128)
        memory = Memory()
        nvml.nvmlDeviceGetHandleByIndex_v2.argtypes = (ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))
        nvml.nvmlDeviceGetName.argtypes = (ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint)
        nvml.nvmlDeviceGetMemoryInfo.argtypes = (ctypes.c_void_p, ctypes.POINTER(Memory))
        if nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)) != 0:
            return "", 0
        if nvml.nvmlDeviceGetName(handle, name, len(name)) != 0:
            return "", 0
        if nvml.nvmlDeviceGetMemoryInfo(handle, ctypes.byref(memory)) != 0:
            return "", 0
        return name.value.decode("utf-8", "replace"), int(memory.total // (1024 * 1024))
    finally:
        nvml.nvmlShutdown()


def run():
    root, data, pipe = validated_environment()
    data.mkdir(parents=True, exist_ok=True)
    real_appdata = os.environ.get("APPDATA")
    cache = Path(os.environ.get("DICTATE_FULL_MODELS") or (str(Path(real_appdata) / "dictate" / "models") if real_appdata else "")).resolve()
    fixture_value = os.environ.get("DICTATE_FULL_FIXTURE")
    fixture_title = os.environ.get("DICTATE_FULL_FIXTURE_TARGET")
    fixture_path = Path(fixture_value).resolve() if fixture_value else None
    if bool(fixture_path) != bool(fixture_title) or (fixture_path and not fixture_path.is_file()):
        raise RuntimeError("Synthetic input needs a real WAV and exact disposable target caption.")
    fake_update = os.environ.get("DICTATE_FULL_FIXTURE_UPDATE")
    fixture_hotkey = os.environ.get("DICTATE_FULL_FIXTURE_HOTKEY")
    if (fake_update or fixture_hotkey) and not fixture_path:
        raise RuntimeError("Fixture update and shortcut overrides require isolated synthetic input.")
    if fake_update and not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}(?:-beta[0-9]{1,3})?", fake_update):
        raise RuntimeError("Invalid synthetic update version.")
    if fixture_hotkey and fixture_hotkey not in ("f9", "ctrl+shift+f10"):
        raise RuntimeError("Unsupported isolated fixture shortcut.")
    os.environ["APPDATA"] = str(data)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.pop("DICTATE_WINUI", None)
    sys.dont_write_bytecode = True
    # A WinExe can give CPython a None stdout/stderr. Keep technical startup
    # diagnostics in scratch; production dictation only logs transcript length.
    sys.stdout = sys.stderr = open(data / "engine.log", "a", encoding="utf-8", buffering=1)
    try:
        return _run(data, pipe, cache, fixture_path, fixture_title, fake_update, fixture_hotkey)
    except BaseException:
        (data / "engine-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise


def _run(data, pipe, cache, fixture_path, fixture_title, fake_update, fixture_hotkey):
    import audio
    import config
    import engine
    import hardware
    import inject
    import main
    import startup
    import ui_bridge
    import updater
    import numpy as np
    from PySide6.QtCore import QTimer

    # Rebind process-local guardrails, never the installed files or settings.
    config.CONFIG_DIR = data / "dictate"
    config.CONFIG_PATH = config.CONFIG_DIR / "settings.json"
    if fixture_path:
        # Prerecorded test input must never affect the desktop audio sessions.
        import ducking
        ducking.Ducker.duck = lambda self: None
        ducking.Ducker.restore = lambda self: None
    startup.is_enabled = lambda: False
    startup.set_enabled = lambda enabled: None
    updater.cleanup_stale_downloads = lambda: None
    hardware._nvidia_gpu = _nvidia_gpu
    ui_bridge.find_ui_exe = lambda: Path(sys.executable)  # constructor selects RemoteBar; this path is never launched
    main.RUNNING_NOTICE_EVENT = "Local\\" + pipe + "-notice"
    ui_bridge.launch_ui = lambda *_: (_ for _ in ()).throw(RuntimeError("This preview never starts a second UI process."))

    if not config.CONFIG_PATH.exists():
        config.save(config.Settings(
            onboarding_complete=True, ptt_key=fixture_hotkey or _TALK_KEY, settings_hotkey=_SETTINGS_KEY,
            start_with_windows=False, auto_update_enabled=True, sound_cues=False, sleep_after_minutes=(0.5 if fixture_path and os.environ.get("DICTATE_FULL_RAM_FIXTURE") == "1" else 10.0),
            device="cuda", model_size="large-v3-turbo",
        ).clamped())
    seed = config.load()
    safe_seed = replace(seed, onboarding_complete=True, start_with_windows=False,
                        ptt_key=fixture_hotkey or seed.ptt_key, settings_hotkey=_SETTINGS_KEY)
    if safe_seed != seed:
        config.save(safe_seed)
    updater.mark_whats_new_seen(main.VERSION)

    def cached_model(self, size, device, *, force_download=False):
        if force_download:
            raise RuntimeError("An offline preview cannot repair a cached model.")
        repo = engine._resolve_repo_id(size)
        if not repo or not cache.is_dir():
            raise RuntimeError("This speech model is not cached for the offline preview.")
        folder = cache / ("models--" + repo.replace("/", "--"))
        ref = folder / "refs" / "main"
        if ref.is_file():
            revision = ref.read_text(encoding="utf-8").strip()
            if re.fullmatch(r"[a-fA-F0-9]{8,64}", revision):
                candidate = folder / "snapshots" / revision
                if engine._snapshot_has_model_bin(candidate):
                    return str(candidate)
        for candidate in sorted((folder / "snapshots").glob("*")):
            if engine._snapshot_has_model_bin(candidate):
                return str(candidate)
        raise RuntimeError("This speech model is not cached for the offline preview.")

    engine.Engine._download_with_progress = cached_model
    engine.Engine.start_gpu_download = lambda self: False
    def blocked_update(self):
        self._set_status(updater.ERROR, "Installing updates is disabled in the isolated preview.")
        return False
    updater.Updater.start_update = blocked_update
    updater.Updater.restart_to_install = blocked_update
    if fake_update:
        if not updater.is_newer(fake_update, main.VERSION):
            raise RuntimeError("The synthetic update must be newer than the current preview.")
        def fetch_fixture_update():
            return {"version": fake_update, "release_notes": "Synthetic preview test only; this release does not exist."}
        updater._fetch_latest_release = fetch_fixture_update

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenMutexW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.OpenMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL

    def regular_dictate_running():
        # Query without reserving the production name or disturbing the actual instance.
        handle = kernel32.OpenMutexW(0x00100000, False, main.MUTEX_NAME)
        if handle:
            kernel32.CloseHandle(handle)
            return True
        return ctypes.get_last_error() != 2  # only ERROR_FILE_NOT_FOUND proves it is absent

    user32 = inject._user32()
    class GuiThreadInfo(ctypes.Structure):
        _fields_ = [
            ("size", wintypes.DWORD), ("flags", wintypes.DWORD),
            *((k, wintypes.HWND) for k in ("active", "focus", "capture", "menu", "move", "caret")),
            ("rect", wintypes.RECT),
        ]
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetGUIThreadInfo.argtypes = (wintypes.DWORD, ctypes.POINTER(GuiThreadInfo))
    user32.GetGUIThreadInfo.restype = wintypes.BOOL
    user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.GetWindowTextW.restype = ctypes.c_int
    def focused_control():
        hwnd = inject.foreground_window()
        if not hwnd:
            return None
        pid = wintypes.DWORD()
        tid = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        info = GuiThreadInfo(ctypes.sizeof(GuiThreadInfo))
        if tid and user32.GetGUIThreadInfo(tid, ctypes.byref(info)) and info.focus:
            return hwnd, info.focus, pid.value
        return None
    def allowed_target():
        if regular_dictate_running():
            return None
        focused = focused_control()
        if not focused or focused[2] == os.getpid():
            return None
        if fixture_title:
            caption = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(focused[0], caption, len(caption))
            if caption.value != fixture_title:
                return None
        return focused

    clipboard_context = threading.local()
    inject.preview_verify_target = lambda: (
        getattr(clipboard_context, "target", None) is None or clipboard_context.target == allowed_target()
    )

    pcm_fixture = None
    if fixture_path:
        import wave
        with wave.open(str(fixture_path), "rb") as wav:
            if (wav.getframerate(), wav.getsampwidth(), wav.getnchannels()) != (16000, 2, 1):
                raise RuntimeError("Review fixture must be mono 16 kHz WAV.")
            pcm_fixture = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32) / 32768.0

    class FixtureMic:
        def __init__(self):
            self.active = False
        def set_device(self, key):
            pass
        def start(self):
            self.active = True
        def latest_window(self):
            return pcm_fixture[: audio.VIS_WINDOW].copy()
        def stop(self):
            was = self.active
            self.active = False
            return pcm_fixture.copy() if was else np.zeros(0, dtype=np.float32)

    class PreviewBridge(ui_bridge.UiBridge):
        def __init__(self, app):
            super().__init__(app._ui_host())
            self.app = app
        def _handle(self, msg):
            if msg.get("type") == "mic_test_start":
                return self.app._start_mic_test(msg.get("device"), live=msg.get("live") is True)
            if msg.get("type") == "mic_test_stop":
                self.app._stop_mic_test(cancelled=True)
                return []
            return super()._handle(msg)

    if fixture_path:
        # Guard capture even while the production constructor pumps its
        # startup handshake loop. The fixture cannot open physical audio.
        audio.MicCapture = lambda *_: FixtureMic()

    class FullApp(main.App):
        _capture_target = None
        _test_capture = None
        _test_timer = None
        _regular_warning_shown = False

        def __init__(self):
            self._pending_update_toast = None
            self._shown_update_toasts = set()
            self._update_toast_timer = None
            super().__init__()

        def _show_ready_notice(self):
            if regular_dictate_running():
                self._notify_regular_conflict()
            elif self._pending_update_toast is None and not self._shown_update_toasts:
                super()._show_ready_notice()

        def _notify_regular_conflict(self):
            if not self._regular_warning_shown and self._shell.connected:
                self._regular_warning_shown = True
                self._notify("Regular Dictate is open. Preview recording is paused.", duration_ms=3000)

        def _on_update_available(self, version, notes):
            super()._on_update_available(version, notes)
            if version not in self._shown_update_toasts:
                self._pending_update_toast = version
                self._queue_update_toast()

        def _queue_update_toast(self):
            if self._update_toast_timer is None:
                self._update_toast_timer = QTimer(self.qt)
                self._update_toast_timer.setSingleShot(True)
                self._update_toast_timer.timeout.connect(self._present_update_toast)
            if not self._update_toast_timer.isActive():
                # Let the same-process WinUI shell finish wiring the tray and bar.
                self._update_toast_timer.start(750)

        def _present_update_toast(self):
            version = self._pending_update_toast
            if not version or version in self._shown_update_toasts or self._quitting:
                return
            if not self.settings.auto_update_enabled:
                return
            if not self._shell.connected or self._dictation_active or self._busy or self._test_capture is not None:
                self._queue_update_toast()
                return
            self._pending_update_toast = None
            self._shown_update_toasts.add(version)
            print(f"preview update toast version={version} duration_ms=2500 fixture={bool(fake_update)}", flush=True)
            self._notify("New update available", duration_ms=2500)

        def _warm_after_launch(self):
            # No prewarming the microphone or allocating speech weights idle.
            self._startup_preload_pending = False

        def _start_command_listener(self):
            pass

        def _fallback_to_builtin_ui(self):
            raise RuntimeError("The one-process preview does not open a legacy UI on failure.")

        def _start_ui_shell(self):
            server = ui_bridge.make_pipe_server(PreviewBridge(self), self.qt, name=pipe)
            if not server.start():
                raise RuntimeError("Could not start the isolated named pipe.")
            self._ui_server = server
            self._shell.server = server
            server.connected.connect(self._on_ui_connected)
            server.disconnected.connect(self._on_ui_disconnected)
            if not self._wait_for_ui(25):
                server.close()
                raise RuntimeError("The hosted WinUI client did not connect.")

        def _on_ui_disconnected(self):
            if getattr(self, "_quitting", False):
                return
            QTimer.singleShot(500, self._quit_if_disconnected)

        def _quit_if_disconnected(self):
            if not self._quitting and not self._ui_server.has_client:
                self._quit()

        def _save_settings_from_ui(self, new):
            super()._save_settings_from_ui(replace(
                new, start_with_windows=False, settings_hotkey=_SETTINGS_KEY
            ))
            if self.settings.auto_update_enabled and self._pending_update_toast is not None:
                self._queue_update_toast()

        def _start_listening(self):
            if regular_dictate_running():
                self.hotkeys.cancel_lock()
                self._notify_regular_conflict()
                return
            self._regular_warning_shown = False
            if self._test_capture is not None or self._busy:
                self.hotkeys.cancel_lock()
                return
            target = allowed_target()
            if target is None:
                self.hotkeys.cancel_lock()
                return
            self._capture_target = target
            super()._start_listening()

        def _stop_listening(self, duration):
            if self._capture_target is None or self._test_capture is not None:
                return
            if self._capture_target != allowed_target() and not self._busy:
                super()._cancel_listening()
                self._capture_target = None
                return
            super()._stop_listening(duration)
            if not self._busy:
                self._capture_target = None

        def _on_finished(self, state, detail):
            super()._on_finished(state, detail)
            self._capture_target = None

        def _work(self, clip):
            clipboard_context.target = self._capture_target
            try:
                if clipboard_context.target is not None:
                    super()._work(clip)
            finally:
                clipboard_context.target = None

        def _mic_reply(self, ok, level=0.0, detail=""):
            self._shell.send({"type": "mic_test_result", "ok": ok, "level": level, "detail": detail})

        def _start_mic_test(self, device, live=False):
            if regular_dictate_running():
                self._mic_reply(False, detail="Close regular Dictate before testing the microphone here.")
                return []
            if not isinstance(device, str):
                self._mic_reply(False, detail="Choose a microphone first.")
                return []
            if self._test_capture is not None or self._dictation_active or self._busy:
                self._mic_reply(False, detail="Finish the current recording first.")
                return []
            mic = FixtureMic() if fixture_path else audio.MicCapture(device)
            self._test_capture = mic
            self._test_peak = 0.0
            self._test_live = live
            try:
                mic.start()
                self._test_started = time.monotonic()
                self._test_timer = QTimer(self.qt)
                self._test_timer.setInterval(70)
                self._test_timer.timeout.connect(self._tick_mic_test)
                self._test_timer.start()
            except Exception:
                self._stop_mic_test(cancelled=True, quiet=True)
                self._mic_reply(False, detail="Couldn’t open this microphone. Check the input and Windows microphone permissions.")
            return []

        def _tick_mic_test(self):
            if self._test_capture is None:
                return
            window = pcm_fixture if fixture_path else self._test_capture.latest_window()
            level = min(1.0, audio.rms_level(window) * 8)
            self._test_peak = max(self._test_peak, level)
            self._shell.send({"type": "mic_test_level", "v": level, "peak": audio.peak_level(window)})
            elapsed = time.monotonic() - self._test_started
            if getattr(self, "_test_live", False):
                if hasattr(self._test_capture, "_frames"):
                    self._test_capture._frames.clear()
                if elapsed >= 600:
                    self._stop_mic_test(cancelled=True)
            elif elapsed >= 2.5:
                self._stop_mic_test()

        def _stop_mic_test(self, cancelled=False, quiet=False):
            timer, self._test_timer = self._test_timer, None
            if timer is not None:
                timer.stop()
                timer.deleteLater()
            mic, self._test_capture = self._test_capture, None
            if mic is None:
                return
            stopped = False
            try:
                mic.stop()
                if hasattr(mic, "_frames"):
                    mic._frames.clear()
                stopped = True
            except Exception:
                pass
            if quiet:
                return
            if not stopped:
                self._mic_reply(False, detail="Couldn’t finish the microphone check.")
            elif cancelled:
                self._mic_reply(False, detail="")
            elif self._test_peak >= .032:
                self._mic_reply(True, self._test_peak, "Microphone picked up sound.")
            else:
                self._mic_reply(False, self._test_peak, "No sound detected. Check the input or mute switch.")

        def _quit(self):
            self._stop_mic_test(cancelled=True, quiet=True)
            if getattr(self, "_dictation_active", False):
                try:
                    self.mic.stop()
                except Exception:
                    pass
            super()._quit()

    app = FullApp()
    print(f"full-preview ready pid={os.getpid()} native_pipe={pipe} fixture={bool(fixture_path)}", flush=True)
    return app.run()
