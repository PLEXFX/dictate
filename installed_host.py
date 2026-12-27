"""Run the installed Dictate engine inside the native Windows application."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sys
import threading
import time
import traceback


IDLE_UPDATE_SECONDS = 10 * 60
IDLE_UPDATE_RECHECK_MS = 45 * 1000


def _windows_idle_seconds():
    class LastInput(ctypes.Structure):
        _fields_ = [("size", wintypes.UINT), ("tick", wintypes.DWORD)]
    try:
        user = ctypes.WinDLL("user32", use_last_error=True)
        info = LastInput(ctypes.sizeof(LastInput), 0)
        user.GetLastInputInfo.argtypes = (ctypes.POINTER(LastInput),)
        user.GetLastInputInfo.restype = wintypes.BOOL
        if not user.GetLastInputInfo(ctypes.byref(info)):
            return None
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetTickCount64.restype = ctypes.c_ulonglong
        elapsed = (kernel.GetTickCount64() - info.tick) & 0xffffffff
        # Ignore anomalous/future timestamps (which otherwise look very old).
        return elapsed / 1000 if elapsed < 0x80000000 else None
    except (OSError, AttributeError):
        return None


def _can_idle_update(app):
    if (app._quitting or app._native_settings_open is not False
            or not app.settings.onboarding_complete or not app._shell.connected
            or app._settings_pending or app._dictation_active or app._busy or app._test_capture is not None
            or app._ptt_preload_pending or app._startup_preload_pending or app._reload_pending
            or app._clipboard_restore is not None or app.engine.gpu_status[0]
            or getattr(app.engine, "fetching", False) is True
            or app.engine.last_status[0] in ("loading", "transcribing")
            or app.hotkeys.active_for_idle_update()):
        return False
    idle = _windows_idle_seconds()
    return idle is not None and idle >= IDLE_UPDATE_SECONDS


def run(pipe, argv, test_dir=""):
    sys.argv = argv
    sys.executable = argv[0]
    sys.frozen = True
    sys._MEIPASS = str(Path(argv[0]).parent / "_internal")
    if test_dir:
        root = Path(test_dir).resolve(strict=True)
        if not Path(argv[0]).resolve().is_relative_to(root) or root.parent == root:
            raise RuntimeError("The temporary install must live inside its own test directory.")
        os.environ["APPDATA"] = str(root / "profile")
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        os.environ["TEMP"] = os.environ["TMP"] = str(root / "temp")
        (root / "temp").mkdir(exist_ok=True)
    logdir = Path(os.environ["APPDATA"]) / "dictate"
    logdir.mkdir(parents=True, exist_ok=True)
    sys.stdout = sys.stderr = (logdir / "engine.log").open("a", encoding="utf-8", buffering=1)
    try:
        return _run(pipe, bool(test_dir))
    except Exception:
        traceback.print_exc()
        raise


def _run(pipe, isolated):
    import audio
    import inject
    import main
    import hardware
    import startup
    import ui_bridge
    import updater
    from PySide6.QtCore import QTimer

    if isolated:
        from hashlib import sha256
        suffix = sha256(os.environ["APPDATA"].casefold().encode()).hexdigest()[:20]
        main.MUTEX_NAME += "-" + suffix
        main.RUNNING_NOTICE_EVENT += "-" + suffix
        main.UPDATED_WINDOW_READY_EVENT += "-" + suffix
        startup.is_enabled = lambda: False
        startup.set_enabled = lambda enabled: None
        updater.Updater.start_update = lambda self, **kwargs: False
        updater.Updater.apply_after_quit = lambda self: False
        updater.Updater.apply_while_idle = lambda self, guard: False
        updater.Updater.restart_to_install = lambda self: False
    if not main.wait_for_restart_parent():
        raise RuntimeError("The previous Dictate instance did not exit.")
    if main.already_running():
        main._signal_running_notice()
        return 0
    hardware._nvidia_gpu = _nvidia_gpu
    ui_bridge.winui_requested = lambda: True
    ui_bridge.find_ui_exe = lambda: Path(sys.executable)
    ui_bridge.launch_ui = lambda *_: (_ for _ in ()).throw(RuntimeError("The installed engine cannot spawn a second UI."))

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
        focused = focused_control()
        if not focused or focused[2] == os.getpid():
            return None
        return focused

    clipboard_context = threading.local()
    inject.preview_verify_target = lambda: (
        getattr(clipboard_context, "target", None) is None or clipboard_context.target == allowed_target()
    )

    class NativeBridge(ui_bridge.UiBridge):
        def __init__(self, app):
            super().__init__(app._ui_host())
            self.app = app
        def _handle(self, msg):
            if msg.get("type") == "settings_visibility":
                opened = msg.get("opened")
                if isinstance(opened, bool):
                    self.app._native_settings_open = opened
                    if not opened:  # the popup's level bar must not keep the mic open
                        self.app._stop_mic_test(cancelled=True, quiet=True)
                return []
            if msg.get("type") == "quiet_update_notice_presented":
                if self.app._quiet_update_pending:
                    self.app._quiet_update_pending = False
                    updater.consume_update_notice(main.VERSION)
                return []
            if msg.get("type") == "mic_test_start":
                return self.app._start_mic_test(msg.get("device"), live=msg.get("live") is True)
            if msg.get("type") == "mic_test_stop":
                self.app._stop_mic_test(cancelled=True)
                return []
            if msg.get("type") == "complete_onboarding":
                self.app.complete_onboarding(msg.get("device"))
                return []
            if msg.get("type") == "update_dialog_presented":
                self.app._mark_current_version_seen()
                main._signal_updated_window_ready()
                return []
            return super()._handle(msg)

    class NativeApp(main.App):
        _capture_target = None
        _test_capture = None
        _test_timer = None
        _regular_warning_shown = False

        def __init__(self):
            self._pending_update_toast = None
            self._shown_update_toasts = set()
            self._update_toast_timer = None
            self._idle_update_timer = None
            self._native_settings_open = None
            super().__init__()
            self._sync_idle_update_timer()

        def _on_update_status_changed(self):
            super()._on_update_status_changed()
            self._sync_idle_update_timer()

        def _apply_settings(self, settings):
            super()._apply_settings(settings)
            self._sync_idle_update_timer()

        def _sync_idle_update_timer(self):
            ready = getattr(self, "updater", None)
            if ready is not None and ready.applies_while_idle and not self._quitting:
                if self._idle_update_timer is None:
                    timer = self._idle_update_timer = QTimer(self.qt)
                    timer.setSingleShot(True)
                    timer.timeout.connect(self._try_idle_update)
                if not self._idle_update_timer.isActive():
                    self._idle_update_timer.start(IDLE_UPDATE_RECHECK_MS)
            elif self._idle_update_timer is not None:
                self._idle_update_timer.stop()

        def _try_idle_update(self):
            if self.updater.apply_while_idle(lambda: _can_idle_update(self)):
                print("[dictate] verified idle update starting", flush=True)
                # Separate from the explicit Quit path: only this installer
                # intent quietly brings the tray back on successful completion.
                self._quit()
                return
            self._sync_idle_update_timer()

        def _on_update_available(self, version, notes):
            super()._on_update_available(version, notes)
            if self.settings.update_mode in ("automatic", "download", "off"):
                return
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
            self._notify("New update available", duration_ms=2500)

        def _ui_setup_pending(self):
            return not self.settings.onboarding_complete

        def _show_first_run(self):
            self._prepare_setup()
            self._shell.send({"type": "show_onboarding"})

        def complete_onboarding(self, device):
            if self.settings.onboarding_complete or not isinstance(device, str) or len(device) > 512:
                return
            self._finish_setup(device)
            print("[dictate] native onboarding completed", flush=True)

        def _show_update_complete(self):
            self._shell.send({"type": "show_update_dialog"})

        def _warm_after_launch(self):
            # No prewarming the microphone or allocating speech weights idle.
            self._startup_preload_pending = False

        def _start_command_listener(self):
            pass

        def _fallback_to_builtin_ui(self):
            raise RuntimeError("The installed app does not open a legacy UI on failure.")

        def _start_ui_shell(self):
            server = ui_bridge.make_pipe_server(NativeBridge(self), self.qt, name=pipe)
            if not server.start():
                raise RuntimeError("Could not start the native named pipe.")
            self._ui_server = server
            self._shell.server = server
            server.connected.connect(self._on_ui_connected)
            server.disconnected.connect(self._on_ui_disconnected)
            if not self._wait_for_ui(25):
                server.close()
                raise RuntimeError("The hosted WinUI client did not connect.")

        def _on_ui_disconnected(self):
            self._native_settings_open = None
            if getattr(self, "_quitting", False):
                return
            QTimer.singleShot(500, self._quit_if_disconnected)

        def _quit_if_disconnected(self):
            if not self._quitting and not self._ui_server.has_client:
                self._quit()

        def _save_settings_from_ui(self, new):
            super()._save_settings_from_ui(new)
            if self.settings.auto_update_enabled and self._pending_update_toast is not None:
                self._queue_update_toast()

        def _start_listening(self):
            if not self.settings.onboarding_complete:
                self.hotkeys.cancel_lock()
                self._show_first_run()
                return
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
            if not isinstance(device, str):
                self._mic_reply(False, detail="Choose a microphone first.")
                return []
            if self._test_capture is not None or self._dictation_active or self._busy:
                self._mic_reply(False, detail="Finish the current recording first.")
                return []
            mic = audio.MicCapture(device)
            self._test_capture = mic
            self._test_peak = 0.0
            self._test_live = live  # the welcome popup's level bar runs until it closes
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
            window = self._test_capture.latest_window()
            level = min(1.0, audio.rms_level(window) * 8)
            self._test_peak = max(self._test_peak, level)
            self._shell.send({"type": "mic_test_level", "v": level, "peak": audio.peak_level(window)})
            elapsed = time.monotonic() - self._test_started
            if getattr(self, "_test_live", False):
                # Only the meter is wanted: keep no audio, and never listen forever.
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


    app = NativeApp()
    print(f"[dictate] standalone engine {main.VERSION} ready in pid {os.getpid()}", flush=True)
    return app.run()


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

