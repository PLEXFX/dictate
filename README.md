# Dictate

**Hold F9, speak, release.** Dictate puts your words into the Windows app you already have open. Your voice is transcribed on your PC, with no account or cloud transcription service.

**[Download Dictate for Windows](https://github.com/PLEXFX/dictate/releases/download/v1.7.0-beta1/Dictate-Setup-1.7.0-beta1.exe)** · [1.7.0 beta 1 release notes](https://github.com/PLEXFX/dictate/releases/tag/v1.7.0-beta1) · [All releases](https://github.com/PLEXFX/dictate/releases)

Windows 11 · x64 installer · 322 MB

![Dictate illustrated demo: click in Notepad, hold F9 while the orange waveform moves, then release to insert “Send the preview to the team on Friday morning.” The bar confirms “Inserted.”](docs/media/hold-speak-release.gif)

*Illustrations recreate the released Windows interface with sample data. They are not screenshots or recordings.*

## What's new in 1.7.0 beta 1

- A redesigned welcome screen with live microphone level, hardware-based speech model recommendations, and download progress.
- Smaller GPU runtime (about 550 MB), reduced graphics memory usage, and automatic lighter-model fallback.
- Smoother motion and clearer activity bar.

## Get started

1. Download **Dictate-Setup-1.7.0-beta1.exe** from the [official release](https://github.com/PLEXFX/dictate/releases/tag/v1.7.0-beta1), then open **Dictate** from Start. You don't need to install Python.
2. Choose your microphone during setup. Let the speech model finish downloading if prompted.
3. Click where the words should go. Hold **F9** while you speak, then release to insert the text.

The beta installer is unsigned, so Windows may warn about an unrecognized publisher. Only use the installer from this repository's Releases page.

## Know when Dictate is listening

The activity bar appears above the taskbar on the display where you start. The waveform responds as you speak; the green **Inserted** message confirms when the text lands.

![Three illustrated Dictate activity bar states: orange waveform while recording, an orange padlock and waveform during hands-free recording, and a green check with Inserted after dictation.](docs/media/activity-bar-states.png)

| To… | Do this |
| --- | --- |
| Talk while holding a key | Hold **F9**, then release to insert. |
| Talk hands-free | With **Tap to keep recording** enabled, tap **F9** to start or finish. Press **Esc** to cancel. |
| Open Settings | Click the Dictate tray icon or press **Ctrl + Alt + D**. |

## Check the mic and make it yours

Open **Settings → Dictation → Test microphone** to see the input level before you start. You can change the talk key, add names under **Words I use**, or turn on **Lower other audio** so speakers don't bleed into the microphone.

![Illustrated Dictation settings: Windows default microphone selected, Test microphone button, and live input level with the message “Speak for a moment. No audio is saved.”](docs/media/microphone-test.png)

[See the full Dictation settings](docs/media/dictation-settings.png) · [Watch the settings tour](docs/media/settings-navigation.gif)

## Updates on your terms

New installs use **Automatic**. Dictate checks GitHub at startup and every four hours while running, then downloads verified updates in the background. Compatible updates install when you quit, or when Windows has been idle for at least ten minutes and Dictate is not busy. An idle update quietly brings back the tray icon. Use **Settings → Updates** to switch to Download only, Manual, or Off.

[See the Updates page](docs/media/update-settings.png) · [1.7 release notes](https://github.com/PLEXFX/dictate/releases/tag/v1.7.0-beta1) · [Changelog](CHANGELOG.md)

## System requirements and privacy

- **Windows 11 and a microphone.** Dictate can run on the CPU. Compatible NVIDIA graphics can use optional GPU acceleration.
- **Audio and text don't leave the PC for transcription.** Dictate doesn't save recordings or keep a transcript history. It briefly uses the Windows clipboard to paste and tries to restore its previous contents.
- **Downloads are separate.** The installer, speech models, optional GPU components, and update checks may use the internet. See the [privacy statement](PRIVACY.md).

## Project links

[Report a bug](https://github.com/PLEXFX/dictate/issues) · [Contribute](CONTRIBUTING.md) · [Build from source](installer/BUILD.md) · [Privately report a security issue](SECURITY.md) · [MIT License](LICENSE)
