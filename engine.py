"""The AI part: a faster-whisper engine with an explicit load/unload lifecycle.

Two things make this different from a plain "load a model and call it":

1. Device is switchable at runtime (CPU or GPU) without restarting the app.
2. The model can sleep -- unload itself after a period of no use -- so an
   always-running dictation tool doesn't permanently hold VRAM or ~600 MB of
   RAM just in case you might talk.

faster-whisper runs on CTranslate2, not PyTorch, so this project deliberately
does not depend on torch (a ~2.5 GB install for what would amount to one
`cuda.is_available()` call). CUDA is detected through CTranslate2 itself, and
the CUDA support libraries come from the small nvidia-* pip packages -- see
_register_cuda_dlls below for why that needs a manual nudge on Windows.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

import numpy as np

import config
import gpu_runtime

# Model downloads go through huggingface_hub (pulled in by faster_whisper).
# Two sources of noise there, neither useful for a local offline tool:
#   - The Hub server sends an "unauthenticated requests" nudge as an
#     X-HF-Warning response header on every anonymous API call; the client
#     just relays it through its own logger. HF_HUB_VERBOSITY caps that
#     logger's level and is read at call time, so setting it here (env, not
#     an in-process logging call) is enough regardless of import order.
#   - The symlink-cache UserWarning goes through Python's warnings module
#     instead, hence the separate env var the warning itself names.
# App-level [dictate] logging (see Engine._log_state) is untouched -- this
# only quiets third-party library chatter, not this app's own diagnostics.
os.environ.setdefault("HF_HUB_VERBOSITY", "error")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

# Engine states, reported to the UI through the state callback.
UNLOADED = "unloaded"
LOADING = "loading"
READY = "ready"
TRANSCRIBING = "transcribing"
ERROR = "error"


def _model_status_name(size: str, device: str) -> str:
    """Compact user-facing model/device text for bars and Settings."""
    return f"{config.model_display_name(size)} · {device.upper()}"

# Files a whisper repo actually needs, mirroring faster_whisper.utils.download_model's
# own allow_patterns -- kept in sync manually since that list isn't exported.
_MODEL_ALLOW_PATTERNS = [
    "config.json",
    "preprocessor_config.json",
    "model.bin",
    "tokenizer.json",
    "vocabulary.*",
]

_cuda_dlls_registered = False
# os.add_dll_directory returns a handle that removes the directory again when
# it is garbage collected. Dropping it looks like it works -- the model loads
# fine -- and then fails much later when CTranslate2 lazily opens cuBLAS on the
# first actual compute. These have to stay alive for the life of the process.
_dll_cookies: list = []


def _register_cuda_dlls() -> None:
    """Make the pip-installed cuBLAS DLLs findable.

    Only cuBLAS: CTranslate2 ships its own cudnn64_9.dll next to itself.

    The nvidia-* wheels drop their DLLs inside site-packages, nowhere Windows
    looks by default, so the GPU path otherwise dies with "cublas64_12.dll is
    not found" even though the package is installed.

    All three steps below are needed. CTranslate2 opens these lazily, by bare
    name, at the first actual compute -- not at import and not at model load --
    so a half-fix looks like it works right up until the first real
    transcription:

    1. add_dll_directory covers loaders that opt into the safe search order.
    2. PATH covers the plain LoadLibrary("name.dll") that CTranslate2 uses,
       which ignores step 1 entirely.
    3. Preloading by full path is the belt and braces: once a module is in the
       process, a later load by bare name resolves to it regardless of search
       order.

    Safe to call when the packages are absent -- the CPU path needs none of it.
    """
    global _cuda_dlls_registered
    if _cuda_dlls_registered or sys.platform != "win32":
        return

    import ctypes
    import importlib.util

    # A Settings-installed runtime lives in Dictate's writable app-data
    # folder, not the read-only install tree.  Make its nvidia namespace
    # visible before finding the DLL subfolders.  Installer-provided files
    # remain supported by the same helper.
    gpu_runtime.activate_runtime()

    spec = importlib.util.find_spec("nvidia")
    if spec is None or not spec.submodule_search_locations:
        return

    bin_dirs: list[Path] = []
    for root in spec.submodule_search_locations:
        lib = Path(root) / "cublas" / "bin"
        if lib.is_dir():
            bin_dirs.append(lib)

    # Settings can open before its optional runtime has been downloaded.
    # Leave this retryable in that state: otherwise the early probe sets the
    # one-shot guard and the fresh DLL folders are never registered after the
    # download completes.
    if not bin_dirs:
        return

    for lib in bin_dirs:
        try:
            _dll_cookies.append(os.add_dll_directory(str(lib)))
        except OSError:
            pass

    if bin_dirs:
        os.environ["PATH"] = (
            os.pathsep.join(str(d) for d in bin_dirs)
            + os.pathsep
            + os.environ.get("PATH", "")
        )

    # Dependency order matters: cublas pulls in cublasLt.
    preload_order = ("cublasLt64_12", "cublas64_12")
    LOAD_WITH_ALTERED_SEARCH_PATH = 0x00000008
    for lib in bin_dirs:
        for name in preload_order:
            dll = lib / f"{name}.dll"
            if dll.exists():
                try:
                    # winmode lets the DLL resolve its own siblings from the
                    # folder it lives in.
                    _dll_cookies.append(
                        ctypes.WinDLL(str(dll), winmode=LOAD_WITH_ALTERED_SEARCH_PATH)
                    )
                except OSError:
                    pass

    _cuda_dlls_registered = True


_cuda_available: bool | None = None
_cuda_probe_lock = threading.Lock()


def cuda_available() -> bool:
    """True when CTranslate2 can actually see a usable CUDA device.

    Cached after the first probe. The first call is genuinely expensive --
    _register_cuda_dlls() loads cuBLAS, then CTranslate2 initialises
    the CUDA driver -- and this runs on the Qt UI thread from both
    update_settings() and SettingsWindow's constructor. Probing once keeps the
    cost to the first Settings open rather than paying it again on every
    settings change, and the lock stops two threads probing at once.

    Whether a GPU exists does not change while the app runs; whether Dictate's
    optional CUDA *runtime* is on disk does, and gpu_runtime.ready_for_cuda()
    answers that separately with a cheap filesystem check.
    """
    global _cuda_available
    if _cuda_available is not None:
        return _cuda_available
    with _cuda_probe_lock:
        if _cuda_available is not None:
            return _cuda_available
        try:
            _register_cuda_dlls()
            import ctranslate2

            _cuda_available = ctranslate2.get_cuda_device_count() > 0
        except Exception:
            _cuda_available = False
        return _cuda_available


def resolve_device(preference: str) -> str:
    """Turn a settings value into a device CTranslate2 will accept.

    'auto' means "GPU if there is one and Dictate's GPU runtime is installed".
    An explicit 'cuda' still falls back to CPU rather than crashing, because a
    driver update, a missing optional runtime, or a second app holding the GPU
    shouldn't take dictation offline entirely.
    """
    if preference == "cpu":
        return "cpu"
    if preference in ("cuda", "auto"):
        return "cuda" if cuda_available() and gpu_runtime.ready_for_cuda() else "cpu"
    return "cpu"


# What a model that will not run on the GPU steps down through, heaviest first,
# before Dictate gives up on the GPU and uses Small on the processor.
_GPU_LADDER = ("large-v3-turbo", "medium.en", "small.en")
_CPU_FALLBACK = "small.en"


def _model_rank(size: str) -> int:
    """Position in config.MODELS, which runs from lightest to heaviest."""
    return [name for name, _note in config.MODELS].index(size)


def _load_steps(size: str, preference: str, device: str) -> list[tuple[str, str]]:
    """The (model, device) pairs worth trying for these settings, best first.

    ``preference`` is what Settings says and ``device`` is what can be used
    right now: asking for the GPU without its files must not put a heavy model
    on the processor, where it takes many seconds per sentence.
    """
    if preference == "cpu":
        steps = [(size, "cpu")]
    elif device == "cuda":
        steps = [(size, "cuda")] + [
            (smaller, "cuda") for smaller in _GPU_LADDER
            if _model_rank(smaller) < _model_rank(size)
        ]
    else:
        steps = []
    last = (min(size, _CPU_FALLBACK, key=_model_rank), "cpu")
    if last not in steps:
        steps.append(last)
    return steps


def compute_type_for(device: str) -> str:
    """How the model's numbers are stored and multiplied on ``device``.

    On the GPU, int8 weights with float16 maths where the card supports it
    (GTX 16-series, RTX and newer); plain int8 on GTX 10-series and older.
    """
    if device != "cuda":
        return "int8"
    try:
        import ctranslate2

        supported = ctranslate2.get_supported_compute_types("cuda")
    except Exception:
        return "int8"
    return "int8_float16" if "int8_float16" in supported else "int8"


def _warm_up(model) -> None:
    """Run one silent second through a freshly loaded GPU model.

    CTranslate2 opens the CUDA libraries at the first real work, not at load, so
    a broken or full GPU can look fine until the first dictation fails.
    """
    segments, _info = model.transcribe(
        np.zeros(16000, dtype=np.float32),
        language="en",
        beam_size=1,
        temperature=0.0,
        vad_filter=False,
        without_timestamps=True,
        condition_on_previous_text=False,
    )
    for _segment in segments:
        pass


def _resolve_repo_id(size_or_id: str) -> str | None:
    """Mirror faster_whisper.utils.download_model's own repo_id resolution.

    Returns None when it can't be determined, so the caller falls back to
    faster-whisper's normal (progress-free) download path rather than guess.
    """
    if "/" in size_or_id:
        return size_or_id
    try:
        from faster_whisper.utils import _MODELS

        return _MODELS.get(size_or_id)
    except Exception:
        return None


def _make_progress_reporter(on_bytes: Callable[[int, Optional[int]], None]):
    """Build a tqdm-duck-typed class for huggingface_hub's ``tqdm_class`` hook.

    Deliberately does not subclass real tqdm: tqdm writes to the console by
    default, and this app may have no console attached at all (the hidden
    startup launch). huggingface_hub.snapshot_download instantiates this
    class several times per call -- an outer bar counting files, plus a pair
    of internal bars counting bytes transferred/reconstructed -- and only
    the byte bars (``unit="B"``) are forwarded to ``on_bytes``. The file bar
    is ignored: for a whisper model it stalls near-complete for most of the
    download (one huge model.bin among a few tiny sidecar files) and would
    read as more broken than showing no percentage at all.

    ``__getattr__`` absorbs any tqdm method this doesn't implement as a
    no-op -- huggingface_hub's internal progress plumbing calls a few
    bookkeeping methods beyond update/close, and a future release adding one
    more should never be able to turn a progress bar into a broken load.
    """

    class _HubProgress:
        def __init__(self, *_args, total=None, initial=0, unit="", desc="", **_kwargs):
            self.total = total
            self.n = initial
            # The Hub counts the same download twice: bytes off the network and
            # bytes written. Following both made the percentage jump about.
            self._forward = unit == "B" and desc != "Downloading bytes"

        def update(self, n=1):
            self.n += n or 0
            if self._forward:
                on_bytes(self.n, self.total)

        def refresh(self):
            pass

        def close(self):
            pass

        @property
        def format_dict(self):
            return {}

        def __enter__(self):
            return self

        def __exit__(self, *_exc_info):
            return False

        def __getattr__(self, _name):
            return lambda *_a, **_k: None

    return _HubProgress


def _snapshot_has_model_bin(snapshot: object) -> bool:
    """Return whether a Hub snapshot is safe to hand to CTranslate2.

    Hugging Face can retain the metadata for an interrupted snapshot.  Its
    local-only lookup may then return that directory even though the large
    model file never finished landing; faster-whisper eventually turns that
    into the unhelpful ``Unable to open file 'model.bin'`` error.  Check the
    one file CTranslate2 must open before treating a cache hit as complete.
    """
    try:
        model_bin = Path(snapshot) / "model.bin"
        return model_bin.is_file() and model_bin.stat().st_size > 0
    except (TypeError, OSError):
        return False


def _is_model_bin_error(exc: Exception) -> bool:
    """Whether CTranslate2 rejected the cached model weights specifically."""
    return "model.bin" in str(exc).lower()


def _expected_bytes(hub, repo_id: str, kwargs: dict) -> int:
    """How many bytes this download will fetch, or 0 when it can't be asked."""
    try:
        files = hub.snapshot_download(repo_id, dry_run=True, **kwargs)
        return sum(int(item.file_size) for item in files if item.will_download)
    except Exception:
        return 0


def _download_size(size: str) -> int:
    """Bytes still to fetch for a model: 0 when it is already here, or unknown."""
    repo_id = _resolve_repo_id(size)
    if not repo_id:
        return 0
    try:
        import huggingface_hub
    except Exception:
        return 0
    return _expected_bytes(huggingface_hub, repo_id, {
        "allow_patterns": _MODEL_ALLOW_PATTERNS,
        "cache_dir": config.model_dir(),
    })


def _predownload_with_progress(
    size: str,
    on_bytes: Callable[[int, Optional[int]], None],
    *,
    force_download: bool = False,
) -> str | None:
    """Pull a model into the local Hub cache while reporting real byte progress.

    Returns the verified snapshot directory when available. Passing that
    directory directly to WhisperModel prevents its second Hub lookup from
    selecting an older, incomplete snapshot after a repair.

    Silent no-op on anything unexpected -- callers normally fall through to
    faster-whisper's own download afterward, so a failure here costs only the
    percentage, never the model load itself. A caller explicitly recovering
    a model.bin load failure can distinguish that ``None`` result and report a
    clear repair error instead of surfacing CTranslate2's cache detail.
    """
    repo_id = _resolve_repo_id(size)
    if not repo_id:
        return None
    try:
        import huggingface_hub
    except Exception:
        return None

    incomplete_snapshot = force_download
    if not force_download:
        try:
            cached = huggingface_hub.snapshot_download(
                repo_id,
                allow_patterns=_MODEL_ALLOW_PATTERNS,
                cache_dir=config.model_dir(),
                local_files_only=True,
            )
            if _snapshot_has_model_bin(cached):
                return str(cached)
            # The cache entry itself exists but lacks model.bin. Make the online
            # request re-fetch it instead of letting faster-whisper reuse this
            # broken snapshot and fail later while opening the model.
            incomplete_snapshot = True
        except Exception:
            pass

    try:
        kwargs = {
            "allow_patterns": _MODEL_ALLOW_PATTERNS,
            "cache_dir": config.model_dir(),
        }
        if incomplete_snapshot:
            kwargs["force_download"] = True
        expected = _expected_bytes(huggingface_hub, repo_id, kwargs)

        def report(done: int, total: Optional[int]) -> None:
            # The Hub's own total grows as it reaches each file, so measure
            # against the size of the whole download, known before it starts.
            on_bytes(done, expected or total)

        snapshot = huggingface_hub.snapshot_download(
            repo_id,
            tqdm_class=_make_progress_reporter(report),
            **kwargs,
        )
        return str(snapshot) if _snapshot_has_model_bin(snapshot) else None
    except Exception:
        return None


class Engine:
    """Owns the whisper model and everything about when it exists in memory.

    All public methods are safe to call from any thread. Transcription and
    loading both happen under one lock, so an idle-unload can never pull the
    model out from under an in-flight transcription.
    """

    # Set when the model in memory is not the one Settings asks for.
    fallback_note = ""
    _fallback_for: Optional[tuple[str, str, str]] = None
    _on_loaded = staticmethod(lambda key, note, gpu_failed: None)

    # A model being downloaded ahead of use (see fetch).
    fetch_status: Optional[tuple[str, float]] = None
    _fetch_pending = ""
    _fetch_thread: Optional[threading.Thread] = None
    _standing_in = False
    _on_fetch = staticmethod(lambda detail, progress: None)

    def __init__(
        self,
        settings,
        on_state: Optional[Callable[[str, str, Optional[float]], None]] = None,
        on_gpu_status: Optional[Callable[[bool, Optional[float]], None]] = None,
        on_loaded: Optional[Callable[[tuple[str, str], str, bool], None]] = None,
        on_fetch: Optional[Callable[[str, Optional[float]], None]] = None,
    ):
        self._settings = settings
        self._on_state = on_state or (lambda state, detail, progress=None: None)
        self._on_gpu_status = on_gpu_status or (lambda downloading, progress=None: None)

        if on_loaded is not None:
            self._on_loaded = on_loaded
        if on_fetch is not None:
            self._on_fetch = on_fetch

        self._model = None
        self._loaded_key: tuple[str, str] | None = None  # (model_size, device)
        self._lock = threading.RLock()
        # First-run setup, the tray's "Load model now" action, and a talk-key
        # press can all request the same warm-up. Keep one worker per active
        # load instead of queueing identical threads behind the model lock.
        self._preload_guard = threading.Lock()
        self._preload_thread: Optional[threading.Thread] = None
        self._last_used = time.monotonic()

        # GPU-runtime download state, tracked independently of the model's own
        # LOADING/READY state. Started only by start_gpu_download(), which is
        # Settings' explicit "Download now" button -- a dictation never
        # triggers it and never waits on it, so this runs on its own detached
        # thread and is only ever polled, never awaited.
        self._gpu_download_thread: Optional[threading.Thread] = None
        self._gpu_download_guard = threading.Lock()
        self._gpu_downloading = False
        self._gpu_progress: Optional[float] = None
        self._gpu_error = ""
        self._state = UNLOADED
        self._detail = ""
        self._progress: Optional[float] = None

        self._stop = threading.Event()
        self._reaper = threading.Thread(target=self._idle_loop, daemon=True)
        self._reaper.start()

    # --- state reporting ---

    def _set_state(
        self, state: str, detail: str = "", progress: Optional[float] = None
    ) -> None:
        self._state = state
        self._detail = detail
        self._progress = progress
        self._log_state(state, detail)
        self._on_state(state, detail, progress)

    @staticmethod
    def _log_state(state: str, detail: str) -> None:
        """Print every state change so the console (run-dictate.bat's window)
        works as a live debugging log -- in particular, so it's possible to
        actually see which device a reload landed on rather than guessing.

        TRANSCRIBING is left out: it fires on every utterance and main.py
        already logs the recognized text for that, which is the useful half.
        """
        if state == LOADING:
            print(f"[dictate] loading model — {detail}" if detail else "[dictate] loading model")
        elif state == READY:
            print(f"[dictate] model ready — {detail}" if detail else "[dictate] model ready")
        elif state == UNLOADED:
            print("[dictate] model unloaded")
        elif state == ERROR:
            print(f"[dictate] model error — {detail}")

    @property
    def state(self) -> str:
        return self._state

    @property
    def last_status(self) -> tuple[str, str, Optional[float]]:
        """The most recent (state, detail, progress) triple, for a UI that
        polls reactively (settings_window.py's refresh_status()) rather than
        wiring its own signal to every _set_state call."""
        return (self._state, self._detail, self._progress)

    @property
    def active_device(self) -> str:
        """The device actually in use, which may differ from the preference."""
        return self._loaded_key[1] if self._loaded_key else ""

    def update_settings(self, settings) -> None:
        """Apply new settings, unloading the model if the choice invalidates it.

        Changing the sleep timer is free. Changing model size or device means
        the resident model is now the wrong one, so it goes and the next
        utterance pays the reload.

        Called synchronously from the UI thread (Settings' ``changed`` signal),
        so this must never block. ``self._lock`` is held by ensure_loaded() for
        the full length of a model/GPU download, which can run for minutes --
        a blocking acquire here would freeze the UI thread for that whole
        window. A non-blocking attempt keeps the UI responsive; if the lock is
        busy, the settings are still recorded and the in-progress or next
        ensure_loaded() call notices the mismatch and reloads on its own.
        """
        old = self._wanted()
        self._settings = settings
        new = self._wanted()
        if old == new:
            return
        if not self._lock.acquire(blocking=False):
            return
        try:
            if self._model is not None:
                self._unload_locked()
        finally:
            self._lock.release()

    def adopt_settings(self, settings) -> None:
        """Take settings that describe what is already loaded, keeping the model."""
        self._settings = settings
        self._fallback_for = None
        self.fallback_note = ""

    # --- model lifecycle ---

    def preload(self) -> bool:
        """Load the model ahead of first use, off the UI thread.

        Returns ``True`` only for the call that started a worker. Repeated
        callers share the active warm-up, which avoids a pile of duplicate
        threads when a person opens Settings and presses the talk key while
        the default model is downloading.
        """
        with self._preload_guard:
            if self._preload_thread is not None and self._preload_thread.is_alive():
                return False
            self._preload_thread = threading.Thread(
                target=self._safe_ensure_loaded, daemon=True
            )
            self._preload_thread.start()
            return True

    def _safe_ensure_loaded(self) -> None:
        try:
            self.ensure_loaded()
        except Exception as exc:
            self._set_state(ERROR, str(exc))

    def _wanted(self) -> tuple[str, str, str]:
        """(model, device asked for, device usable right now)."""
        preference = self._settings.device
        return (self._settings.model_size, preference, resolve_device(preference))

    def ensure_loaded(self):
        with self._lock:
            wanted = self._wanted()
            size, preference, device = wanted
            if self._model is not None and (
                self._loaded_key == (size, device) or self._fallback_for == wanted
            ):
                return self._model
            if self._model is not None:
                self._unload_locked()

            _register_cuda_dlls()
            # A big model still on its way must not hold up dictation.
            stand_in = size == self._fetch_pending and _model_rank(size) > _model_rank(_CPU_FALLBACK)
            steps = _load_steps(_CPU_FALLBACK if stand_in else size, preference, device)
            self._load_first_that_works(wanted, steps, stand_in=stand_in)
            return self._model

    def _load_first_that_works(
        self, wanted, steps, *, gpu_failed: bool = False, stand_in: bool = False
    ) -> None:
        """Try each (model, device) in turn and keep the first that works."""
        size, preference, _device = wanted
        failure: Optional[BaseException] = None
        refused = gpu_failed  # a model that was all here would not run
        for step_size, step_device in steps:
            self._set_state(
                LOADING, f"Preparing {_model_status_name(step_size, step_device)}"
            )
            files_ready = False
            try:
                snapshot = self._download_with_progress(step_size, step_device)
                files_ready = _snapshot_has_model_bin(snapshot)
                self._model = self._load_model(step_size, step_device, snapshot)
                break
            except Exception as exc:
                failure = exc
                # A card that fails with the files in hand is the GPU's doing;
                # without them it may only be a missing connection.
                gpu_failed = gpu_failed or (step_device == "cuda" and files_ready)
                refused = refused or files_ready
                print(f"[dictate] {_model_status_name(step_size, step_device)} failed: {exc}")
                import gc

                gc.collect()
        else:
            raise failure

        key = (step_size, step_device)
        self._loaded_key = key
        self._last_used = time.monotonic()
        asked = "cpu" if preference == "cpu" else "cuda"
        self._standing_in = stand_in
        if key == (size, asked):
            self._fallback_for = None
            self.fallback_note = ""
        else:
            # Kept until a settings change, explicit reload or idle unload, so
            # a busy GPU gets another try later.
            self._fallback_for = wanted
            where = {"cpu": "CPU", "cuda": "GPU"}
            name = config.model_display_name(size)
            if stand_in:
                why = f"{name} is still downloading."
            elif refused:
                why = f"{name} would not run on the {where[asked]}."
            elif failure is not None:
                why = f"{name} could not be downloaded."
            else:
                why = "The GPU files are not ready."
            self.fallback_note = (
                f"{why} Using {config.model_display_name(step_size)} "
                f"on the {where[step_device]} for now."
            )
        self._set_state(READY, f"{_model_status_name(*key)} ready")
        self._on_loaded(key, self.fallback_note, gpu_failed)

    def _load_model(self, size: str, device: str, snapshot: str | None):
        """Load one model, repairing a damaged download once."""
        from faster_whisper import WhisperModel

        def load(model_ref: str):
            return WhisperModel(
                model_ref,
                device=device,
                compute_type=compute_type_for(device),
                download_root=config.model_dir(),
            )

        try:
            model = load(str(snapshot) if _snapshot_has_model_bin(snapshot) else size)
        except Exception as exc:
            if not _is_model_bin_error(exc):
                raise
            # A nonempty but truncated/corrupt blob can pass the filesystem
            # check. Repair once, at the point where CTranslate2 proves it
            # unusable, and load the returned snapshot path so the retry cannot
            # select the stale one.
            self._set_state(
                LOADING, f"Repairing {config.model_display_name(size)} download"
            )
            repaired = self._download_with_progress(size, device, force_download=True)
            if not _snapshot_has_model_bin(repaired):
                raise RuntimeError(
                    "Couldn't repair the speech model download. "
                    "Check your connection and try again."
                ) from exc
            model = load(str(repaired))
        if device == "cuda":
            _warm_up(model)
        return model

    def _step_down(self) -> None:
        """Swap a GPU model that just failed for the next one down."""
        wanted = self._wanted()
        failed = self._loaded_key
        steps = _load_steps(*wanted)
        steps = steps[steps.index(failed) + 1:] if failed in steps else steps
        self._model = None
        self._loaded_key = None
        import gc

        gc.collect()
        self._load_first_that_works(wanted, steps, gpu_failed=True)

    # --- downloading ahead of use ---

    @property
    def fetching(self) -> bool:
        return self._fetch_thread is not None

    def fetch(self, size: str) -> None:
        """Download a model without loading it, with Small first so that dictation
        can start while a bigger one is still arriving."""
        with self._preload_guard:
            self._fetch_pending = size
            if self._fetch_thread is not None:
                return  # the running download picks the new choice up next
            self._fetch_thread = threading.Thread(target=self._run_fetch, daemon=True)
            self._fetch_thread.start()

    def _run_fetch(self) -> None:
        while True:
            target = self._fetch_pending
            try:
                self._fetch_models(target)
            except Exception as exc:
                print(f"[dictate] model download failed: {exc}")
            with self._preload_guard:
                if self._fetch_pending == target:  # nothing newer was asked for
                    self._fetch_pending = ""
                    self._fetch_thread = None
                    break
        if self.fetch_status is not None:
            self.fetch_status = None
            self._on_fetch("", None)
        self._replace_stand_in()

    def _fetch_models(self, target: str) -> None:
        sizes = [target]
        if _model_rank(target) > _model_rank(_CPU_FALLBACK):
            sizes.insert(0, _CPU_FALLBACK)
        parts = [_download_size(size) for size in sizes]
        total = sum(parts)
        done = 0
        shown = 0.0
        last_emit = time.monotonic()
        for size, part in zip(sizes, parts):
            def on_bytes(n: int, _total: Optional[int], base: int = done, part: int = part) -> None:
                nonlocal shown, last_emit
                if not total:
                    return
                frac = min(1.0, (base + min(n, part)) / total)
                now = time.monotonic()
                if frac <= shown or (frac < 1.0 and frac - shown < 0.01 and now - last_emit < 0.1):
                    return
                shown, last_emit = frac, now
                self.fetch_status = (f"Downloading speech model · {int(frac * 100)}%", frac)
                self._on_fetch(*self.fetch_status)

            _predownload_with_progress(size, on_bytes)
            done += part

    def _replace_stand_in(self) -> None:
        """Swap Small for the model that was asked for, now that it has arrived."""
        with self._lock:
            if self._model is None or not self._standing_in:
                return
            self._unload_locked()
        self.preload()

    def start_gpu_download(self) -> bool:
        """Public, explicit trigger for Settings' own "Download now" button --
        for someone who skipped the GPU task at install time and wants the
        files fetched without switching Processing to GPU first.

        Returns False (no-op) when there's no real GPU, or the files are
        already on disk -- both cheap, side-effect-free checks the caller can
        use to decide whether to show progress at all.
        """
        if not cuda_available() or not gpu_runtime.needs_download(gpu_available=True):
            return False
        self._ensure_gpu_download_started()
        return True

    def _ensure_gpu_download_started(self) -> None:
        """Kick off the CUDA compute-DLL download on its own detached thread.

        Idempotent, and the check-and-set is done under a lock. Two callers can
        genuinely arrive at once (the Settings button and a dictation's own
        load path), and an unsynchronised check let both pass it: two full
        multi-gigabyte downloads, then two runs of download_and_install()
        racing each other's ``rmtree``/``move`` over the same target folder --
        which is exactly the half-populated tree that its temp-dir-then-swap
        design exists to prevent.
        """
        with self._gpu_download_guard:
            if self._gpu_downloading:
                return
            self._gpu_downloading = True
            self._gpu_progress = 0.0
            self._gpu_error = ""
            self._gpu_download_thread = threading.Thread(
                target=self._run_gpu_download, daemon=True
            )
        # Publish the start before a fast failure can publish completion.
        # _gpu_downloading guards the interval before the worker starts too.
        self._on_gpu_status(True, 0.0)
        try:
            self._gpu_download_thread.start()
        except Exception as exc:
            self._gpu_error = "GPU download could not start. Try again."
            self._gpu_downloading = False
            self._gpu_progress = None
            self._on_gpu_status(False, None)
            print(f"[dictate] GPU setup could not start: {exc}")

    def _run_gpu_download(self) -> None:
        """Fetch the CUDA compute DLLs a Core-only install doesn't ship with.

        Runs off the model lock entirely -- a dictation on CPU must be able
        to proceed while this is in flight. A failed download just leaves
        needs_download() true again for next time; _invalidate_for_gpu_ready()
        below only ever un-sticks a *successful* download.
        """
        last_frac = 0.0
        last_emit = time.monotonic()
        # gpu_runtime.download_and_install() now fetches all three packages
        # concurrently, each on its own thread -- this callback can fire
        # from any of them at once, so the throttle's own read-modify-write
        # of last_frac/last_emit needs a lock it didn't need back when
        # everything called in from one thread in sequence.
        throttle_lock = threading.Lock()

        def on_bytes(n: int, total: int) -> None:
            nonlocal last_frac, last_emit
            if not total:
                return
            frac = min(1.0, n / total)
            with throttle_lock:
                now = time.monotonic()
                if frac < 1.0 and frac - last_frac < 0.01 and now - last_emit < 0.1:
                    return
                last_frac, last_emit = frac, now
            self._gpu_progress = frac
            self._on_gpu_status(True, frac)

        success = False
        self._gpu_error = ""
        try:
            success = bool(gpu_runtime.download_and_install(on_bytes))
        except Exception as exc:
            print(f"[dictate] GPU setup error: {exc}")
        finally:
            if not success:
                self._gpu_error = "GPU download failed. Check your connection and try again."
            self._gpu_downloading = False
            self._gpu_progress = None
            self._on_gpu_status(False, None)
            if success:
                self._invalidate_for_gpu_ready()

    @property
    def gpu_error(self) -> str:
        return self._gpu_error

    def _invalidate_for_gpu_ready(self) -> None:
        """Drop a resident CPU model once the GPU runtime finishes downloading
        successfully and the user still wants GPU, so the next
        ensure_loaded() reloads onto CUDA instead of staying on CPU forever.

        Non-blocking on purpose, same reasoning as update_settings(): this
        runs at the tail of the download thread, not the UI thread, but a
        transcription could be mid-flight holding the lock right now and
        this must not make the download thread wait on it either.
        """
        if not self._lock.acquire(blocking=False):
            return
        try:
            wanted_device = resolve_device(self._settings.device)
            if (
                wanted_device == "cuda"
                and self._loaded_key is not None
                and self._loaded_key[1] != "cuda"
                and not gpu_runtime.needs_download(gpu_available=True)
            ):
                self._unload_locked()
        finally:
            self._lock.release()

    @property
    def gpu_status(self) -> tuple[bool, Optional[float]]:
        """(downloading, progress) for a UI that polls reactively, same
        pattern as last_status. progress is None while indeterminate."""
        return (self._gpu_downloading, self._gpu_progress)

    def _download_with_progress(
        self, size: str, device: str, *, force_download: bool = False
    ) -> str | None:
        """Report real percentage while a first-time model download runs.

        A no-op for an already-cached model: _predownload_with_progress's own
        local_files_only check finds it and returns immediately, so this
        never adds a percentage flicker to the common fast-load path.
        """
        last_frac = 0.0
        last_emit = time.monotonic()

        def on_bytes(n: int, total: Optional[int]) -> None:
            nonlocal last_frac, last_emit
            if not total:
                return
            frac = min(1.0, n / total)
            if frac <= last_frac:
                return
            now = time.monotonic()
            # Throttled so a fast connection's flood of callbacks doesn't
            # flood the UI thread with state changes.
            if frac < 1.0 and frac - last_frac < 0.01 and now - last_emit < 0.1:
                return
            last_frac, last_emit = frac, now
            pct = int(frac * 100)
            self._set_state(
                LOADING,
                f"Downloading {config.model_display_name(size)} · {device.upper()} · {pct}%",
                frac,
            )

        if force_download:
            return _predownload_with_progress(size, on_bytes, force_download=True)
        return _predownload_with_progress(size, on_bytes)

    def _unload_locked(self) -> None:
        self._model = None
        self._loaded_key = None
        self._fallback_for = None
        # CTranslate2 frees its VRAM when the model object is collected, and
        # CPython won't necessarily collect it promptly on its own.
        import gc

        gc.collect()
        self._set_state(UNLOADED, "")

    def unload(self) -> None:
        with self._lock:
            if self._model is not None:
                self._unload_locked()

    def reload(self) -> None:
        """Force a fresh load even if a matching model is already resident.

        ensure_loaded() dedupes on (model_size, device) and would otherwise
        serve the cached model as-is -- this is for when the settings key
        hasn't changed but the model itself should be reloaded anyway.
        """
        with self._lock:
            self._unload_locked()
        self.preload()

    def _idle_loop(self) -> None:
        """Unload the model once it has gone unused for the configured time."""
        while not self._stop.wait(5.0):
            s = self._settings
            if not s.sleep_enabled or self._model is None:
                continue
            if time.monotonic() - self._last_used < s.sleep_after_minutes * 60:
                continue
            # Skip the unload if a transcription grabbed the lock in the
            # meantime; the next pass five seconds later will catch it.
            if self._lock.acquire(blocking=False):
                try:
                    if self._model is not None and self._state == READY:
                        self._unload_locked()
                finally:
                    self._lock.release()

    def shutdown(self) -> None:
        self._stop.set()
        # Quit runs on Qt's thread. Never wait behind a model download or
        # transcription. Workers are daemons; process exit frees their model.
        if self._lock.acquire(blocking=False):
            try:
                if self._model is not None:
                    self._unload_locked()
            finally:
                self._lock.release()

    # --- the actual work ---

    def _transcription_options(self) -> dict:
        options = {
            "language": "en",
            "beam_size": 1,      # dictation is short and clean; greedy is
                                   # noticeably faster and rarely worse here
            "vad_filter": True,  # drop leading/trailing silence from the
                                   # key press and release
            "condition_on_previous_text": False,
        }
        if self._settings.vocabulary:
            # Whisper treats this as a recognition hint, not a literal
            # replacement list. It helps uncommon names and product terms
            # without changing ordinary speech into a command language.
            options["initial_prompt"] = (
                "Names and terms that may appear: "
                + ", ".join(self._settings.vocabulary)
                + "."
            )
        return options

    def transcribe(self, audio: np.ndarray) -> str:
        """Turn float32 16 kHz mono samples into text. Blocking; call off-UI."""
        if audio.size == 0:
            return ""
        with self._lock:
            model = self.ensure_loaded()
            self._set_state(TRANSCRIBING, "")
            def run(active) -> str:
                segments, _info = active.transcribe(
                    audio, **self._transcription_options()
                )
                return "".join(seg.text for seg in segments).strip()

            try:
                try:
                    text = run(model)
                except Exception as exc:
                    if not self._loaded_key or self._loaded_key[1] != "cuda":
                        raise
                    # A game or another app can take the GPU between
                    # dictations. Finish this one a step lower.
                    print(f"[dictate] transcription failed on the GPU: {exc}")
                    self._step_down()
                    text = run(self._model)
                    self._set_state(TRANSCRIBING, "")
            finally:
                self._last_used = time.monotonic()
                if self._model is not None:
                    self._set_state(
                        READY,
                        f"{_model_status_name(*self._loaded_key)} ready",
                    )
            return text
