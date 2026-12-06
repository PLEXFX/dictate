# Standalone installer

Use Windows x64, .NET 10, Inno Setup and the locked CPython version in
`standalone-runtime.json`. Run these from the repository root with the pinned
project environment:

```powershell
uv sync --locked
dotnet publish ui/DictateUI.csproj -c Release -p:Platform=x64 -p:DebugType=None -o dist/winui
uv run --locked python installer/stage-standalone.py --publish dist/winui --output dist/standalone
uv run --locked pyinstaller dictate-updater.spec
& 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe' installer/dictate.iss
```

Use a clean staging output. The installer requires the in-process engine,
retains installed CUDA files, and removes the old companion UI on upgrade.
Never publish a package made with `TestRoot` or a payload containing
`Dictate-isolated-test.marker`. The legacy main PyInstaller target is not a
release installer input.
