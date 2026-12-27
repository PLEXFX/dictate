# Standalone installer

Use Windows x64, .NET 10, Inno Setup and the locked CPython version in
`standalone-runtime.json`. Run these from the repository root with the pinned
project environment:

```powershell
uv sync --locked
dotnet publish ui/DictateUI.csproj -c Release -p:Platform=x64 -p:DebugType=None -o dist/winui
uv run --locked python installer/stage-standalone.py --publish dist/winui --output dist/standalone
uv run --locked pyinstaller installer/dictate-updater.spec
& 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe' installer/dictate.iss
```

Use a clean staging output. The installer requires the in-process engine,
retains installed CUDA files, and removes the old companion UI on upgrade.
Never publish a package made with `TestRoot` or a payload containing
`Dictate-isolated-test.marker`. The legacy main PyInstaller target is not a
release installer input.


After building the **production** installer (not TestRoot), generate its
background-update capability marker. The marker filename is bound to the
exact version and installer SHA-256. Upload it to the same GitHub release
as the installer. Never generate or publish this marker for an old installer
without the /DICTATEBACKGROUND protocol, or a test build.

    powershell -File installer/new-background-update-marker.ps1 installer/Output/Dictate-Setup-<version>.exe

The first release introducing this updater may still show the old updater's
restart UI on upgrade. Later compatible releases install silently when the
user chooses Quit from the tray. Legacy or missing-marker installers are
never applied silently; they remain available through the manual restart path.


For idle updates, upload the additional version- and SHA-bound
`Dictate-Idle-Install-v1-*.txt` marker emitted by the same script next to
the installer and original background marker. Older clients ignore it.
An installer without this exact matching marker is never used for idle
apply; it can still support quiet apply on explicit Quit. Idle apply
requires Automatic mode, a verified staged update, and at least ten
minutes without input while Dictate is free of recording, processing, or
open Settings. The installer relaunches the tray only after a successful
idle install; explicit Quit does not relaunch. If setup fails after the
app has exited, launch Dictate normally and retry via Settings or Quit;
the updater does not repeat an idle attempt for that staged package.
