"""Stage the standalone Windows payload from a synced CPython 3.12 venv.

Run through the pinned project venv after publishing the WinUI application.
The existing, separately built splash helper is staged by Inno Setup.
"""
from __future__ import annotations

import argparse
import json
import platform
import shutil
import sys
from pathlib import Path
from sysconfig import get_path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
MANIFEST = json.loads((BASE / "standalone-runtime.json").read_text(encoding="utf-8"))
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pdb", "*.obj")
FORBIDDEN = {"Dictate-isolated-test.marker", "full_preview.py", "pyvenv.cfg", "python.exe"}


def copy_item(origin: Path, dest: Path) -> None:
    if not origin.exists() or origin.name in FORBIDDEN:
        raise RuntimeError(f"Invalid runtime input: {origin.name}")
    if origin.is_dir():
        shutil.copytree(origin, dest, ignore=IGNORE)
    else:
        shutil.copy2(origin, dest)


def project_file(name: str) -> Path:
    """Code lives in src, the icon in assets, the changelog and license at the top."""
    found = [path for path in (ROOT / "src" / name, ROOT / "assets" / name, ROOT / name) if path.is_file()]
    if len(found) != 1:
        raise RuntimeError(f"Expected one project file named {name}, found {len(found)}.")
    return found[0]


def stage(publish: Path, output: Path) -> None:
    if platform.system() != "Windows" or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise RuntimeError("The standalone package requires Windows x64.")
    if platform.python_version() != MANIFEST["python"]:
        raise RuntimeError(f"Use locked CPython {MANIFEST['python']}.")
    python = Path(sys.base_prefix)
    sites = Path(get_path("purelib"))
    if python == Path(sys.prefix):
        raise RuntimeError("Use the project's locked virtual environment.")
    if output.exists() or output == publish or not (publish / "Dictate.exe").is_file():
        raise RuntimeError("Use a new staging folder and a complete WinUI publish.")
    if FORBIDDEN & set(x.name for x in publish.iterdir()):
        raise RuntimeError("The WinUI build contains review or development files.")
    for name in MANIFEST["python_modules"]:
        if Path(name).name != name or not (sites / name).exists():
            raise RuntimeError(f"Locked runtime component missing: {name}")
    shutil.copytree(publish, output, ignore=IGNORE)
    internal = output / "_internal"
    home = internal / "python"
    source = internal / "engine"
    source.mkdir(parents=True)
    home.mkdir()
    for name in ("python312.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt", "DLLs"):
        copy_item(python / name, home / name)
    shutil.copytree(python / "Lib", home / "Lib", ignore=shutil.ignore_patterns(
        "__pycache__", "site-packages", "*.pyc", "test", "idlelib", "ensurepip", "venv", "turtledemo", "tkinter"))
    out_sites = home / "Lib" / "site-packages"
    out_sites.mkdir()
    for name in MANIFEST["python_modules"]:
        copy_item(sites / name, out_sites / name)
    for name in MANIFEST["project_files"]:
        if Path(name).name != name:
            raise ValueError(f"Invalid project file in manifest: {name}")
        copy_item(project_file(name), source / name)
    copy_item(ROOT / "assets" / "fluent", source / "assets" / "fluent")
    copy_item(ROOT / "assets" / "icon.ico", internal / "icon.ico")
    copy_item(ROOT / "CHANGELOG.md", internal / "CHANGELOG.md")
    print(f"Staged standalone Dictate using {len(MANIFEST['distributions'])} locked runtime distributions.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--publish", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    args = cli.parse_args()
    stage(args.publish.resolve(), args.output.resolve())

