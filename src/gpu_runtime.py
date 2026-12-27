"""On-demand GPU (CUDA) compute runtime for an installed build.

A Core-only install has no nvidia-cublas-cu12 DLLs on disk at all -- they
are an optional download. GPU
*detection* still works without them (the system's own NVIDIA driver
answers "is there a CUDA device", not these files), so a Core-only install
on a real GPU machine can select "GPU" in Settings today and just silently
fall back to CPU when CTranslate2 can't find the compute libraries. This
module lets that moment become a real download instead of a silent no-op.

Fetches straight from PyPI rather than re-hosting a copy on every GitHub
release, but only the exact file named below, and only if its SHA-256 matches.

Only cuBLAS is needed: CTranslate2 ships its own small cudnn64_9.dll, and
Whisper never calls into the rest of cuDNN. Installs from before that was
known still have cudnn and cuda_nvrtc folders; they are simply left alone.

Only meaningful for a frozen build. The dev/uv workflow already has cuBLAS as
an ordinary pyproject.toml dependency.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import shutil
import sys
import tempfile
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Optional

from updater import _download, _sha256

# Maps each PyPI package to the subdirectory name engine.py's own
# _register_cuda_dlls() searches for under nvidia/<name>/bin.
_PACKAGE_SUBDIRS = {
    "nvidia-cublas-cu12": "cublas",
}
# Each file is pinned: version, address, SHA-256 and size. Changing one means
# changing installer/download-gpu-runtime.ps1 and uv.lock with it
# (tests/test_first_run.py checks that all three agree).
_PINNED_WHEELS = {
    "nvidia-cublas-cu12": (
        "12.9.2.10",
        "https://files.pythonhosted.org/packages/20/e2/fc9a0e985249d873150276d5afb02e39a66817fedbf1a385724393e505ed/"
        "nvidia_cublas_cu12-12.9.2.10-py3-none-win_amd64.whl",
        "623f43027d40d44ceadf0043f002bd25cf353e8f13ce90b9a87057019f560661",
        553162896,
    ),
}


def _bundled_runtime_dir() -> Path:
    """Return the optional runtime laid down by the installer, if any."""
    base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return base / "nvidia"


def runtime_dir() -> Path:
    """Where Settings installs CUDA DLLs for a frozen Dictate build.

    ``_internal`` is part of the installed program.  It is fine for the
    installer to write there, but it is not a dependable write target for a
    normal, non-elevated Dictate process (and can be locked after CUDA has
    loaded).  Put a later Settings download in Dictate's existing user data
    instead.  ``is_installed`` still accepts an installer-provided runtime in
    ``_internal`` so checked installs continue to work unchanged.
    """
    if getattr(sys, "frozen", False):
        appdata = Path(os.environ.get("APPDATA", Path.home()))
        return appdata / "dictate" / "gpu-runtime" / "nvidia"
    try:
        spec = importlib.util.find_spec("nvidia")
        if spec and spec.submodule_search_locations:
            return Path(list(spec.submodule_search_locations)[0])
    except Exception:
        pass
    return Path()


def runtime_dirs() -> tuple[Path, ...]:
    """All usable frozen-runtime locations, preferred user copy first."""
    if not getattr(sys, "frozen", False):
        return ()
    candidates = (runtime_dir(), _bundled_runtime_dir())
    return tuple(dict.fromkeys(candidates))


def _has_required_bins(base: Path) -> bool:
    return all((base / subdir / "bin").is_dir() for subdir in _PACKAGE_SUBDIRS.values())


def installed_runtime_dir() -> Optional[Path]:
    """Return a complete CUDA runtime location, preferring the user copy."""
    for base in runtime_dirs():
        if _has_required_bins(base):
            return base
    return None


def activate_runtime() -> None:
    """Make the selected downloaded ``nvidia`` namespace importable.

    PyInstaller's ``_internal`` folder is already on ``sys.path``.  A
    post-install runtime is intentionally not, so add its parent before
    engine.py asks importlib for the namespace package and refresh import
    caches.  This is a no-op until all required DLL folders exist.
    """
    base = installed_runtime_dir()
    if base is None:
        return
    parent = str(base.parent)
    if parent in sys.path:
        sys.path.remove(parent)
    sys.path.insert(0, parent)
    importlib.invalidate_caches()

    # Normally nothing imports ``nvidia`` before engine.py registers the
    # DLLs.  Keep this safe when a diagnostic or a future dependency did:
    # namespace packages need the new package directory in __path__ too.
    package = sys.modules.get("nvidia")
    locations = getattr(package, "__path__", None)
    if locations is not None and str(base) not in locations:
        locations.insert(0, str(base))


def is_installed() -> bool:
    if not getattr(sys, "frozen", False):
        return False
    return installed_runtime_dir() is not None


def ready_for_cuda() -> bool:
    """True when this build has the CUDA DLLs needed for inference.

    Development uses the project's installed Python packages directly. A
    packaged Dictate install instead needs the optional runtime files in its
    own ``_internal\\nvidia`` folder before presenting GPU as usable.
    """
    return not getattr(sys, "frozen", False) or is_installed()


def needs_download(*, gpu_available: bool) -> bool:
    """True exactly when there's a real CUDA device but our compute DLLs
    aren't on disk -- the one case a download can actually fix. Takes
    ``gpu_available`` rather than calling engine.cuda_available() itself to
    avoid a circular import (engine.py is the caller here).
    """
    return bool(getattr(sys, "frozen", False) and gpu_available and not is_installed())


def download_and_install(
    on_progress: Optional[Callable[[int, int], None]] = None
) -> bool:
    """Fetch and install the CUDA compute DLLs. Never raises -- a failure
    just means needs_download() stays true and the caller's existing
    CPU-fallback path (engine.py's GPU-load try/except) handles the rest.

    Each package downloads and extracts on its own thread. ``on_progress``
    reports one combined (bytes-so-far, total-bytes) pair, so the caller sees
    one smooth number. A file whose SHA-256 does not match its pin is never
    opened.

    Builds the full nvidia/ tree in a temp directory first and only then
    swaps it into place with one move, so an interrupted download or a
    process killed partway through never leaves is_installed() seeing a
    half-populated folder as complete.
    """
    if not getattr(sys, "frozen", False):
        return False

    wheels = [(package, *_PINNED_WHEELS[package][1:]) for package in _PACKAGE_SUBDIRS]
    total = sum(size for _p, _u, _sha, size in wheels)
    progress_lock = threading.Lock()
    done_by_package = {package: 0 for package, *_rest in wheels}

    def report() -> None:
        if on_progress is None or not total:
            return
        with progress_lock:
            done = sum(done_by_package.values())
        on_progress(done, total)

    try:
        with tempfile.TemporaryDirectory(prefix="dictate-gpu-") as tmp:
            tmp_path = Path(tmp)
            extract_root = tmp_path / "nvidia"
            extract_root.mkdir()

            def fetch_and_extract(package: str, url: str, digest: str, size: int) -> None:
                wheel_path = tmp_path / f"{package}.whl"

                def on_chunk(n: int, _total: Optional[int]) -> None:
                    with progress_lock:
                        done_by_package[package] = n
                    report()

                _download(url, wheel_path, on_chunk)
                if _sha256(wheel_path) != digest:
                    raise RuntimeError(f"{package} did not match its expected SHA-256")
                with progress_lock:
                    done_by_package[package] = size
                report()

                subdir = _PACKAGE_SUBDIRS[package]
                prefix = f"nvidia/{subdir}/bin/"
                with zipfile.ZipFile(wheel_path) as zf:
                    members = [
                        m for m in zf.namelist() if m.startswith(prefix) and not m.endswith("/")
                    ]
                    if not members:
                        raise RuntimeError(f"wheel for {package} had no files under {prefix}")
                    zf.extractall(tmp_path, members)
                wheel_path.unlink(missing_ok=True)

            with ThreadPoolExecutor(max_workers=len(wheels)) as executor:
                futures = [
                    executor.submit(fetch_and_extract, *wheel) for wheel in wheels
                ]
                for future in as_completed(futures):
                    future.result()  # re-raises here if that worker failed

            target = runtime_dir()
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
            shutil.move(str(extract_root), str(target))
    except Exception as exc:
        print(f"[dictate] GPU runtime download failed: {exc}")
        return False

    return is_installed()
