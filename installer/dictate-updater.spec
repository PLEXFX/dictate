"""Package the updater splash separately from the standalone app."""
import os

ROOT = os.path.dirname(SPECPATH)
FOREIGN_ICU = {"icuuc.dll", "icudt78.dll"}

splash_a = Analysis(
    [os.path.join(ROOT, "src", "update_splash.py")],
    pathex=[],
    binaries=[],
    datas=[(os.path.join(ROOT, "assets", "icon.ico"), ".")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
# The splash imports QtCore too, so it needs the same filter; 1.4.2-beta1
# shipped the foreign ICU in updater\_internal as well.
splash_a.binaries = [entry for entry in splash_a.binaries if entry[0].lower() not in FOREIGN_ICU]
splash_pyz = PYZ(splash_a.pure)

splash_exe = EXE(
    splash_pyz,
    splash_a.scripts,
    [],
    exclude_binaries=True,
    name="dictate-updater",
    icon=os.path.join(ROOT, "assets", "icon.ico"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)

splash_coll = COLLECT(
    splash_exe,
    splash_a.binaries,
    splash_a.zipfiles,
    splash_a.datas,
    strip=False,
    upx=False,
    name="dictate-updater",
)
