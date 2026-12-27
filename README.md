<div align="center">

<img src="docs/media/dictate-icon.png" alt="Dictate icon" width="112" height="112">

<h1>Dictate</h1>

<h3>Hold a key, speak, release.<br>Your words land in the app you're already using.</h3>

[![Newest release](https://img.shields.io/github/v/release/PLEXFX/dictate?include_prereleases&label=release&color=ff9d42)](https://github.com/PLEXFX/dictate/releases) [![Windows 11 x64](https://img.shields.io/badge/Windows-11%20x64-59636e)](#download) [![License: MIT](https://img.shields.io/badge/license-MIT-59636e)](LICENSE)

[Download](#download) · [How to use it](#how-to-use-it) · [Speech models](#speech-models) · [Privacy](#privacy) · [Help](#help)

</div>

![Illustrated demo: F9 is held while speaking and the bar moves. On release, the sentence appears in a note and the bar says Inserted.](docs/media/dictate-demo.svg)

**Dictate is free voice typing for Windows that runs on your own PC.** There's no account, no word limit, and your voice is never sent to a transcription service.

## Download

<!-- release:start -->

| System | Version | File | Size |
| --- | --- | --- | --- |
| Windows 11, 64-bit | 1.7.0 beta 1 | [Dictate-Setup-1.7.0-beta1.exe](https://github.com/PLEXFX/dictate/releases/download/v1.7.0-beta1/Dictate-Setup-1.7.0-beta1.exe) | 322 MB |

Released December 27, 2026. [See what's new in Dictate 1.7.0 beta 1](https://github.com/PLEXFX/dictate/releases/tag/v1.7.0-beta1) or browse [all releases](https://github.com/PLEXFX/dictate/releases).

<!-- release:end -->

Run the installer, open **Dictate** from Start, and pick your microphone. The speech model downloads the first time.

> [!NOTE]
> This is a beta and the installer isn't signed yet, so Windows may warn about an unknown publisher. Only download it from this repository.

## How to use it

| To do this | Press |
| --- | --- |
| Dictate | Hold <kbd>F9</kbd>, speak, release |
| Dictate hands-free | Tap <kbd>F9</kbd> to start, tap again to finish |
| Cancel a hands-free recording | <kbd>Esc</kbd> |
| Open Settings | <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>D</kbd> |

You can change the talk key in Settings. Add names and unusual words under **Words I use** so Dictate recognizes them.

### What the bar is telling you

| Bar | Meaning |
| --- | --- |
| <img src="docs/media/bar-listening.svg" alt="Orange waveform" width="220"> | **Listening.** Release the key to finish. |
| <img src="docs/media/bar-hands-free.svg" alt="Padlock and orange waveform" width="220"> | **Hands-free.** Keep talking, then tap to finish. |
| <img src="docs/media/bar-inserted.svg" alt="Green check, Inserted" width="220"> | **Done.** The text is in your app. |

## Speech models

Dictate picks one for your PC during setup. You can switch at any time.

| Model | Memory | Good for | Picked for you when |
| --- | --- | --- | --- |
| Tiny | ~150 MB | Speed over accuracy | |
| Base | ~250 MB | Older PCs | |
| **Small** | ~600 MB | Everyday dictation | No NVIDIA card, or one with 3 GB or less |
| Medium | ~1.8 GB | Difficult audio | NVIDIA card with 4 GB or more |
| **Large v3 Turbo** | ~1.9 GB | Best accuracy | NVIDIA card with 8 GB or more |

## Privacy

| Stays on your PC | Uses the internet |
| --- | --- |
| Your voice | Downloading a speech model |
| The text you dictate | Downloading optional NVIDIA files |
| Your settings and word list | Checking GitHub for updates |

Dictate doesn't save recordings or keep a transcript. It uses the clipboard for a moment to paste, then tries to put back the text you had copied. [Read the full privacy statement](PRIVACY.md).

## Help

<details>
<summary>Do I need a graphics card?</summary>

No. Without one, Dictate runs on the processor. A supported NVIDIA card makes the larger models practical.

</details>

<details>
<summary>Is it hearing me?</summary>

Open **Settings > Dictation > Test microphone** and speak. The level should move. The test doesn't save audio.

</details>

<details>
<summary>How do updates work?</summary>

New installs download and verify updates in the background, then install them when you quit or when the PC has been idle for ten minutes. Change this in **Settings > Updates** to Download only, Manual or Off.

</details>

<details>
<summary>Something isn't working</summary>

[Report a bug](https://github.com/PLEXFX/dictate/issues/new/choose) with your Dictate and Windows versions. Please leave out anything private you dictated.

</details>

## For developers

[Build from source](installer/BUILD.md) · [Contribute](CONTRIBUTING.md) · [Report a security issue](SECURITY.md) · [Changelog](CHANGELOG.md)

Speech recognition uses Whisper through [faster-whisper](https://github.com/SYSTRAN/faster-whisper). Dictate is available under the [MIT License](LICENSE).
