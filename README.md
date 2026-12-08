# Dictate

**Hold a key, speak, and keep typing.** Dictate turns your voice into text in the app you're already using. It runs on your Windows 11 PC without an account or a cloud transcription service.

[Download the Windows beta](https://github.com/PLEXFX/dictate/releases/tag/v1.6.0-beta1) · [All releases](https://github.com/PLEXFX/dictate/releases) · [Report an issue](https://github.com/PLEXFX/dictate/issues)

![Illustrated demo: the Dictate waveform appears while F9 is held, changes when the key is released, then the sentence “Send the gallery link on Friday” appears in an example notes editor.](docs/media/hold-speak-release.gif)

*Illustrated demo with sample text. All visuals below are recreations, not screenshots or recordings.*

## Get started

1. Open the [beta release](https://github.com/PLEXFX/dictate/releases/tag/v1.6.0-beta1) and download **Dictate-Setup-1.6.0-beta1.exe** from Assets. You don't need to install Python.
2. Run the installer, open **Dictate** from Start, and choose your microphone in the welcome screen. If needed, let the speech model download before your first dictation.
3. Click in a text field, hold **F9**, speak, then release. The activity bar appears above the taskbar on the display where you start dictating. When Dictate finishes, it pastes the text into your app.

**Windows warning:** The beta installer is unsigned. Windows may warn about an unrecognized publisher. Only download the installer from this repository's official Releases page.

| Do this | How |
| --- | --- |
| Dictate a quick thought | Hold **F9** to talk, then release to paste. |
| Speak without holding the key | Tap **F9** to keep recording, then tap it again to finish. **Esc** cancels. This uses the **Tap to keep recording** option. |
| Open Settings | Click the Dictate tray icon or press **Ctrl + Alt + D**. |

## Make it yours

Pick and test a microphone, change the talk key, or add names and unfamiliar words for Dictate to recognize. **Lower other audio** turns down sound from other apps while you speak. It starts on for new setups; an upgrade preserves your choice.

![Illustrated Dictation settings with a microphone selector, Test microphone button, F9 binding, and toggles for tap-to-record and lowering other audio.](docs/media/dictation-settings.png)

![Illustrated animation switching between the Dictation and Updates pages from the Settings sidebar.](docs/media/settings-navigation.gif)

## Updates on your terms

With **Check automatically** on, Dictate checks GitHub at startup and every 24 hours while it runs. A brief notice tells you when a new version is available. You choose when to download it and when to restart to install it. You can also check manually in **Settings > Updates**.

![Illustrated Updates page showing Check for updates, Check automatically, and View release notes.](docs/media/update-settings.png)

**What's new in 1.6:** The speech engine, Settings, and activity bar run in one Windows process. The bar follows the display where you start recording, and first-run setup now uses native Windows controls. [Read the release notes](https://github.com/PLEXFX/dictate/releases/tag/v1.6.0-beta1) or see the [full changelog](CHANGELOG.md).

## Privacy and system requirements

- **Windows 11.** Dictate can transcribe on the CPU. Compatible NVIDIA graphics can use optional GPU acceleration.
- **Voice and text stay on your PC.** Dictate does not save recordings or keep a transcript history. It uses the Windows clipboard briefly to paste and tries to restore the previous contents.
- **Downloads are separate from dictation.** The installer, speech model, optional GPU components, and update checks may use the internet. Dictate does not send microphone audio or dictated text to those services.

See the [privacy statement](PRIVACY.md) for details.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for bug reports and source setup, and [the build guide](https://github.com/PLEXFX/dictate/blob/main/installer/BUILD.md) for packaging. Use [SECURITY.md](SECURITY.md) to report a security issue privately.

Dictate is available under the [MIT License](LICENSE).
