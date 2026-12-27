# Changelog

All notable changes to Dictate are documented here.

This project follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.7.0-beta1] - 2026-12-27

### Added

- The welcome popup shows a live microphone level and what Dictate found on this PC (for example "RTX 4070 SUPER: GPU, Large v3 Turbo"), with Change for processing and model, and a download button when the GPU files are missing.
- The speech model starts downloading as soon as the popup opens. While a big model downloads, you can finish setup and dictate with Small.
- A new install picks its model by graphics memory: Large v3 Turbo from 8 GB, Medium from 4 GB, Small at 3 GB, and Small on the CPU otherwise. A model you picked yourself stays picked, and existing settings are not changed.
- "Finish setup" in the tray menu, and the talk key now reopens the welcome popup if you chose Later.
- A one-time offer to switch to the GPU for people the old Setup checkbox left on the CPU.
- A new microphone level meter, in Settings and the welcome popup, that turns red near the loudest level and says when you are too loud.
- The welcome popup's rows ease in and open smoothly, unless Windows animations are off.

### Changed

- GPU files are now about 550 MB instead of 1.3 GB, because only cuBLAS is needed. Existing GPU files keep working and are not downloaded again.
- The GPU uses `int8_float16` (`int8` on GTX 10-series and older), which needs much less graphics memory than before with the same accuracy in testing.

### Fixed

- Ticking the GPU box in Setup now ends up on the GPU.
- If a model will not run on the GPU, Dictate steps down to a lighter one, then to Small on the CPU, and tells you, instead of running the same heavy model on the CPU.
- The download percentage no longer jumps backwards.
- The faint box and shadow around the activity bar are gone; only the bar itself is drawn.
- GPU files are a fixed version and are checked against their SHA-256 before use.


## [1.6.4-beta1] - 2026-12-16

### Test release

- No feature changes. This public prerelease checks that Dictate 1.6.3-beta1 can download, install, and quietly reopen from the tray after Windows becomes idle.

## [1.6.3-beta1] - 2026-12-16

This test beta verifies the new background updater from 1.6.2-beta1.

### Added

- In Automatic mode, Dictate can install compatible future updates after ten minutes without keyboard or mouse input, then quietly restore its tray icon. Active dictation and open Settings take precedence.

### Fixed

- Ctrl+letter shortcuts now keep the letter name when Windows delivers a control character instead of printable text.

## [1.6.2-beta1] - 2026-12-16

### Added

- New installs check for updates on launch and download verified updates in the background. Compatible updates install silently when you quit Dictate from the tray.
- Choose Automatic, Download only, Manual, or Off in Settings. Existing installations keep control over whether an update is installed.
- The activity bar shows the new version after a successful background update. Open the Dictate window for the What's new button and release notes.

## [1.6.1-beta1] - 2026-12-11

### Security

- Updated the certificate bundle used for model downloads, the model-cache file lock,
  and the bundled audio decoder. Transcription still runs on your PC.

## [1.6.0-beta1] - 2026-12-06

### Changed

- Dictate runs its speech engine, Settings, and activity bar in one Windows process.
- The activity bar follows the display where you start dictating. Settings and first-run setup use native Windows controls.
- Lower other audio is on by default for new settings. Existing choices are preserved.
- Update checks show a brief notice when a new version is available.

## [1.5.3-beta1] - 2026-11-13

### Fixed

- Removed the rectangular Windows outline around the new activity bar.

## [1.5.2-beta1] - 2026-11-13

### Changed

- Settings pages now use a brief fade when Windows animations are enabled.
- Removed the thin outline around the new activity bar.

## [1.5.1-beta1] - 2026-11-13

### Changed

- The new Windows 11 interface is now the default. In **Settings > Appearance**,
  choose the new or old interface; Dictate restarts with your choice and keeps
  your other settings. The old interface remains available as a fallback.

## [1.5.0-beta1] - 2026-11-13

### Added

- **A new interface, available as a beta.** Settings, the activity bar and
  the tray icon and menu are redrawn as a native Windows 11 program. It is
  off by default: start it from the Start Menu shortcut **Dictate (new
  interface, beta)**. Your current interface stays the default and is used
  automatically if the new one cannot start.

### Fixed

- Updating no longer fails to relaunch the update window when another
  program's ICU library is on the system path; the build leaves those files
  out and the installer removes stale copies.

## [1.4.3-beta1] - 2026-09-24

### Added

- **Lower other audio** (Settings > Dictation > Recording, off by default):
  while the talk key is held, every other app plays at half its own volume
  so speaker audio bleeds less into the microphone. Dictate's own cues are
  unaffected, a slider moved mid-recording is left where the user put it,
  and a crash mid-recording is repaired on the next launch.

### Changed

- Opening GPU setup or update details from the Settings downloads rail now
  briefly highlights the button you were sent to.

### Fixed

- Dictate no longer fails to start after installing 1.4.2-beta1. That
  installer bundled an incompatible ICU library that broke Qt at launch; the
  build no longer includes it and this update removes the leftover copy.

## [1.4.2-beta1] - 2026-09-14

### Fixed

- Updates now replace PySide6 and Qt's version-locked runtime files as one
  set, preventing the Windows startup error where `QtCore` cannot load a
  required procedure.

## [1.4.1-beta1] - 2026-09-14

### Fixed

- Holding the talk key can no longer interrupt a recording with a false
  **No microphone detected** message when you pause to think. Dictate now
  checks for silent audio only after you release the key.
- Rapidly pressing the talk key no longer reopens the Windows microphone
  stream faster than the audio driver can safely settle.
- The activity bar no longer double-exposes two messages during a fast state
  change, and its resize animation now stays synchronized on high-refresh-rate
  displays.
- Update verification and GPU detection no longer flash a console window.
- The tray icon now remains a correctly sized plain microphone icon; available
  updates are shown in its tooltip and in Settings instead of with a tray dot.

## [1.4.0-beta.1] - 2026-09-07

### Added

- Hardware-aware Processing controls: plain **Processing** (CPU/GPU) and
  **Model** choices replace the old combined preset list, backed by a small
  local hardware check that recommends the best option without changing your
  existing choice.
- Settings navigation and status icons now use Windows 11's own Segoe Fluent
  Icons instead of a mix of bundled SVGs at different weights; **Appearance**
  shows a paint palette instead of a gear, and every dropdown in Settings has
  a real down-arrow chevron.
- A small amber dot appears on the system tray icon while an update is known
  (available, downloading, verifying, or ready to restart), with no popup or
  activity-bar interruption.

### Changed

- The microphone list now shows one row per physical device instead of
  repeating it once per Windows audio API it's registered under.
- Update-available status uses a distinct amber download-arrow icon, no
  longer the same spinning glyph used for active checking/downloading/
  installing.
- Settings' update notice now sizes itself to its own text instead of
  inheriting the previous state's box height.
- VRAM is now reported by rounding instead of always flooring, so a
  12,282 MB card no longer reads as "11 GB."

### Fixed

- The activity bar no longer snaps to the bottom-left instead of
  re-centering when the bar-width slider is dragged after the bar has
  auto-hidden.
- The tray icon's update-notification dot no longer makes that state read
  as a different overall icon size than the plain icon; the logo itself
  never moves or resizes.
- The "model/GPU ready" activity-bar state now actually shows its
  confirmation text instead of a silent pulse.
- Quitting Dictate no longer waits behind an in-progress model download or
  transcription.
- A GPU acceleration download that fails to start or complete now reports a
  retryable error instead of silently doing nothing.
- Instant "no microphone" detection now fires the moment a broken mic is
  obvious, instead of after the talk key is released.
- Fixed a text-clipping glitch on the activity bar's error/notice pop-in
  transition.

## [1.3.2-beta.1] - 2026-08-24

### Fixed

- Speech-model loading now repairs a corrupt or partial cached `model.bin`
  once and retries from the repaired download, instead of showing the raw
  internal filename error.

## [1.3.1-beta.1] - 2026-08-24

### Fixed

- On a Core-only install, downloading optional NVIDIA GPU support later from
  Settings now saves the runtime in Dictate's writable app-data folder. It no
  longer completes and immediately asks to download the same files again.
- GPU DLL setup now retries after those optional files arrive, so opening
  Settings before the download no longer prevents Dictate from using the GPU.
- An incomplete locally cached speech-model download now refreshes itself
  instead of failing with an `Unable to open file 'model.bin'` error.

## [1.3.0-beta.1] - 2026-08-20

### Changed

- Settings now opens with compact page headers instead of a repeated Dictate
  banner, uses one responsive grouped-row layout throughout, and adds bundled
  Microsoft Fluent icons to the navigation rail.
- **Words I use** now opens as an in-place Settings page and saves changes
  automatically. The Updates page now leads with one status message, version
  and last-check information, and one primary update action, with release notes
  and automatic-check details kept below it.
- The Settings rail now hides its passive **Up to date** row and keeps only the
  app version in the footer. The rail status returns when a download, update,
  setup action, error, or restart needs attention.
- Removed the separate transient message beneath the version, so saving,
  model, and settings messages can no longer resize the rail footer. Relevant
  progress and errors now stay beside the control they belong to.
- Settings now states the 24-hour background update cadence directly, shows
  every updater state in both the rail and Updates page, and turns the verified
  **Restart Dictate** actions orange.

### Fixed

- The rail's update text now stays attached to its button while the Settings
  window is moved or resized. Its nested opacity layers were removed so Qt no
  longer leaves cached text behind while the rail control changes position.
- An update that was already found remains downloadable from Settings after
  automatic future checks are turned off.

## [1.2.3-beta.1] - 2026-08-20

### Fixed

- The update progress window no longer lingers on screen after the updated
  app has already opened. It now gives up waiting for the app's ready
  signal after a few seconds of a confirmed-successful install, instead of
  the full 90-second safety window.
- Fixed the update progress window's recovery relaunch: after an install
  failure it now finds the real Dictate install to reopen, instead of
  looking next to its own temporary progress-window copy.
- Holding the talk key now shows the activity bar instantly, even on the
  very first press after launch. It no longer waits for the microphone
  device to finish opening before giving any visual feedback.

## [1.2.2-beta.1] - 2026-08-20

### Fixed

- Dictate no longer fails to launch, with no window and no error, when the
  settings file holds an invalid value — every setting now falls back to its
  default instead.
- Saving a setting while in Light mode no longer briefly repaints the
  activity bar with the Dark accent color.
- Settings' toggle switches now follow the selected Light/Dark/System color
  mode instead of always following the raw Windows theme, so they no longer
  mismatch the rest of the page under a Light or Dark override.
- A dictation that cannot use the clipboard for paste is now typed instead of
  silently discarded.
- "Check for updates" now always confirms the result, including when an
  update was already found or already staged.
- Settings' Update and GPU-download buttons no longer get stuck on
  "Checking…" or "Downloading…" indefinitely.
- Undo no longer blocks the interface while it settles focus on the
  previous app.
- Dictate now starts correctly for a second signed-in Windows user on the
  same PC.

## [1.2.1-beta.1] - 2026-08-19

### Changed

- Update availability now stands out in Settings with an orange status dot
  and a clear **Update available** download action.

### Fixed

- Published updates now include the installer release asset required by the
  in-app launch check, so installed builds can discover and download them.
- Added regression coverage for the launch-time update check's activity-bar
  notification and click-to-download action.

## [1.2.0-beta.1] - 2026-08-19

### Added

- Every version change now opens its bundled release notes once after launch,
  including upgrades installed manually instead of through Dictate's updater.
- Settings now has a permanent **What's new** footer button above GitHub. It
  opens the current version's notes in a theme-matched modal with a clear
  **Close** action.

### Changed

- Aligned the version label with the What's new and GitHub footer text in
  Settings.

### Fixed

- The in-app updater now runs its progress window from a temporary copy, so
  Windows no longer blocks Setup from replacing `dictate-updater.exe` with an
  access-denied prompt during installation.

## [1.1.0-beta.1] - 2026-08-19

### Changed

- Removed the live transcript preview from the activity bar and Settings. It
  will return only when it can be smooth, accurate, and representative of the
  words being spoken.
- Refined Settings and the post-update page around a minimal Windows 11
  layout. Privacy now opens and returns with a short in-place transition.
- Reorganized Settings into focused Dictation, Activity bar, Appearance,
  Updates, and Privacy pages behind a persistent Windows-style navigation
  rail. GitHub and version details now live in its minimal footer.
- Moved download and update status into one adaptive rail control above
  GitHub. Update downloads now stop at a persisted, verified “Restart to
  finish” state, and the installer is revalidated before Dictate launches it.

### Removed

- Removed Settings reset-to-default actions. Changes now remain in place until
  you choose a different value yourself.

### Added

- `prepare-release-notes.bat` now copies the exact version-specific release
  body from this changelog for GitHub. The in-app post-update page receives
  that matching release body automatically after an update.
- Added a live activity-bar width control from 180–280 px. The new 200 px
  default is slightly shorter, and its interruption-safe spring follows rapid
  slider changes without restarting, drifting, or cropping the waveform.

## [1.0.3-beta.1] - 2026-08-18

### Added

- A fresh install now opens Settings immediately and starts the default
  **Small English** CPU model download in the background. Settings shows the
  real progress, and holding the talk key while it downloads clearly says
  that recording continues while the speech model finishes downloading.
- Setup can download the optional NVIDIA GPU acceleration files during a
  fresh install, with a real percentage progress bar in the installer. If
  you skip it, Settings provides the explicit **Download now** path later.
- Settings has a compact **Downloads & installs** control at the top. It
  stays out of the way when idle, then smoothly expands to show model, GPU,
  or update progress and takes you straight to the relevant setting.

### Changed

- Settings and the dictation bar now use an opaque Windows 11-style surface
  with a System, Light, or Dark color choice. The old transparency option has
  been removed.
- GPU acceleration is only available when Dictate's optional runtime files
  are actually installed. Until then, Dictate safely stays on CPU and
  GPU-only choices are unavailable instead of implying that acceleration is
  ready.
- GPU runtime downloads inside Dictate now fetch their three packages in
  parallel while keeping one smooth combined progress indicator.
- Model names throughout the app are human-readable: for example, **Small
  English** instead of `small.en`.
- Uninstalling now asks whether to keep downloaded models, GPU files, and
  Settings data, so a later reinstall does not needlessly download them again.

### Fixed

- The updater splash now remains visible until the updated Dictate window has
  rendered, removing the blank waiting period during an in-app update.
- Repeated first-run/model warm-up requests share one worker instead of
  starting duplicate downloads.
- The installer's GPU-progress handoff and uninstall cleanup recover from
  brief Windows file locks instead of silently failing or leaving data behind.

## [1.0.2-beta.1] - 2026-08-18

### Added

- GPU acceleration files now start downloading automatically as soon as
  Dictate launches (if GPU was chosen at install) or the moment you pick GPU
  in Settings — no need to start a dictation first. A new "GPU acceleration"
  row in Settings → Advanced shows live progress and a "Download now" button
  for anyone who skipped it earlier. Dictation stays fully usable on CPU the
  whole time it downloads.
- The Settings window now uses Windows' own Acrylic transparency effect when
  "Transparency effects" is turned on in Windows, and falls back to a solid
  light/dark background when it's off.

### Fixed

- The tray's "Check for updates" stayed clickable and silently did nothing
  when "Check for updates automatically" was turned off in Settings. It now
  matches Settings' own button and disables itself instead.

## [1.0.1-beta.1] - 2026-08-18

### Fixed

- Changing a setting (like the speech model or GPU/CPU) while a model or GPU
  download was already in progress could freeze the app until that download
  finished. Settings now apply instantly even mid-download.

## [1.0.0-beta.1] - 2026-08-17

### Added

- A small progress window now bridges the gap after clicking "Restart now" —
  Dictate used to close and leave the screen empty for up to a minute while
  the installer ran silently. It shows install progress, relaunches Dictate
  automatically if the install fails, and closes on its own once done.
- The floating bar now shows a compact **Downloading model…** label with a
  determinate progress fill when a selected speech model needs to download.
  Swapping to an already-cached model keeps the quieter loading sweep.

### Changed

- Update verification now checks the SHA-256 GitHub itself computes for the
  installer asset instead of a separate `.exe.sha256` file, so releases only
  have one file to download. Installs on 0.2.4-beta.1 and earlier won't see
  this release as an available update — their built-in updater still expects
  the old sidecar file, which no longer gets published; a manual reinstall
  is needed to move onto this update path.
- Installer size grew from 93MB to about 130MB to include the new update
  progress window's own bundled runtime.

## [0.2.4-beta.1] - 2026-08-17

### Added

- Speech models now download into Dictate's own app-data folder, separate
  from other apps' caches. Settings includes an **Open model folder** button
  so you can inspect or clear only Dictate's downloaded models.
- The existing Enhanced Preview and update-failure notices now also appear on
  Dictate's floating bar. When **Also show Windows notifications** is on, the
  same short message is mirrored to Windows.

### Changed

- Rewrote Dictate's existing notifications as short, readable messages that
  fit comfortably in the floating toast: startup, already-open, updates,
  copied dictation, undo refusals, and Enhanced Preview feedback.

## [0.2.3-beta.1] - 2026-08-17

### Changed

- Updates no longer download in the background the moment a check finds one.
  Dictate now shows "Update available," and downloads, verifies, and
  installs only after you click it — one click does the whole thing, with no
  separate "now click again to install" step afterward.
- The installer is about 90% smaller (93 MB vs ~1.07 GB): GPU acceleration
  files are no longer bundled into every install regardless of whether the
  machine has a card. Setup detects an NVIDIA card and offers to enable GPU
  acceleration; the files still download on demand the first time Dictate
  actually needs them, exactly as they already did when switching to GPU
  from Settings.
- Privacy is now a page you navigate to inside Settings instead of a
  separate window.

### Added

- Real download progress bars in Settings for updates, GPU acceleration,
  and speech-model downloads, instead of only a text percentage.
- "Also show Windows notifications" in Settings. Dictate's own floating-bar
  notification is always on; turn this on to also mirror it as a normal
  Windows notification.
- Dictate now tells you when it's open and ready, and again if you try to
  open a second copy while it's already running.
- A GitHub link next to Privacy in Settings.
- Uninstalling now also removes your settings, so a later reinstall starts
  completely fresh — including the first-run welcome screen.

### Fixed

- "Check for updates" could sometimes silently do nothing when clicked — a
  timing gap meant the click occasionally landed in the moment before the
  button had a chance to disable itself. It now disables the instant you
  click it.
- Longer notification text no longer gets cut off mid-sentence — it wraps
  onto a second line instead.

## [0.2.2-beta.1] - 2026-08-17

### Fixed

- An applied update no longer leaves its ~1 GB download sitting in your temp
  folder forever — old ones are now cleaned up automatically the next time
  Dictate starts.

## [0.2.1-beta.1] - 2026-08-17

### Fixed

- Update checking actually works now. It never has before: GitHub's
  "latest release" endpoint excludes prereleases, and every Dictate release
  so far has been a beta, so that check has 404'd silently since the first
  one and always reported "you're on the latest version" no matter what was
  actually out. It also required a checksum sidecar file that no release had
  ever included, which would have kept blocking it even once the first
  problem was fixed. Update checks now look at the full release list and a
  checksum sidecar is published with every release going forward.

## [0.2.0-beta.2] - 2026-08-17

### Added

- Tap the talk key instead of holding it and recording stays on until you tap
  it again, so a long passage no longer has to be dictated with a finger held
  down. Holding still works exactly as before — the two are told apart by how
  long the key was down, so there is no second binding to learn. Esc discards a
  locked recording, and one stops itself after five minutes rather than holding
  the microphone open indefinitely. A "Tap to keep recording" toggle in Settings
  turns the gesture off for anyone who wants the key to stay hold-only.
- A third sound cue marking the moment recording locks on: the same two notes as
  the other cues, at one pitch, because locking is the one state where nothing
  is changing. Every cue is now held to a shared loudness rather than only a
  shared peak, so the new one cannot come out louder than the two already there.
- "Undo last dictation" in the tray menu, which takes back the text Dictate just
  pasted. It refuses whenever it cannot be confident that text is still the last
  change in that window — if you have typed or clicked there since, if the window
  has closed, after 30 seconds, or if the window will not come forward — because
  Dictate cannot read another application's undo history and a wrong undo would
  destroy work it never wrote.
- A live transcript preview above the waveform while you talk: an empty
  connected lip opens into a compact one-line card, then grows to a two-line
  card as a second row appears, without moving the waveform or the newest
  line. The older line fades and rises out of view as a new one arrives, and
  the still-unsettled tail of what you just said stays dimmed until a second
  pass confirms it. An optional "Enhanced preview (Alpha)" mode runs a second,
  independent CPU model so this rolling preview never has to wait behind the
  final transcription — it downloads its own small model on first use, warns
  if a machine looks too slow for it, and can be turned off without affecting
  final transcription at all. The whole preview can be switched off from
  Settings if you'd rather the bar stay a plain waveform.

### Changed

- Advanced settings is now a real Windows 11 expander: a full-width card
  matching the settings groups above it, with the label on the left and a
  chevron on the right that rotates through 180 degrees as the section opens.
  The rotation, the panel's height and its fade all run on one duration and one
  curve, since they are one gesture.
- The bar's capsules now glow a touch brighter and more saturated the louder
  you speak, instead of holding one flat accent colour regardless of volume.
- Words in the live preview settle into place with a brief rise and a cool
  fade from the accent colour back to normal text, rather than snapping
  straight to full opacity the instant a second pass confirms them.
- An always-visible idle bar (the "always show" setting) now breathes very
  slightly at its centre instead of sitting perfectly flat, so it reads as
  alive rather than stuck.

## [0.1.2-beta.3] - 2026-08-17

### Security

- Dictate has no code-signing certificate yet, so update checks no longer
  refuse to run because of that. Updates still require the exact
  `PLEXFX/dictate` release URL and a matching SHA-256 checksum; there is
  just no Authenticode signature check layered on top until a signed
  release exists. See `SECURITY.md` for the current update trust model.

## [0.1.2-beta.2] - 2026-08-17

### Security

- Updates now accept only the exact release assets from `PLEXFX/dictate`,
  require a matching SHA-256 sidecar, and verify Dictate's pinned Windows
  code-signing certificate before offering an installer.
- Added a public privacy statement and security-reporting policy.

### Changed

- Settings now gives Dictate Update its own Windows-style section with check,
  download, restart, and post-update What's New states.
- `run-dictate.bat` no longer leaves a console window open behind the app —
  it hands off to `pythonw.exe` and closes immediately, matching the
  installed app's behavior. Errors still show a readable window with a
  pause. Use `run-dictate-debug.bat` when you want to see `[dictate]` status
  lines and errors live in a console.
- The debug console (`run-dictate-debug.bat`) sets its window title to
  "Dictate — debug console" and prints aligned columns for `help` and
  `status` instead of a single run-on line.

### Added

- A "Check for updates automatically" toggle in Settings, plus a matching
  installer checkbox on first install. Turning it off stops the 24h
  background check and the manual "Check for updates" button immediately —
  Dictate never contacts GitHub while it's off.
- A simple "Words I use" editor for local names, brands, and technical terms.
  Dictate passes the list to Whisper as recognition context without sending it
  anywhere or treating it as text replacement rules.
- A "Copy last dictation" tray action. It keeps only the most recent result in
  memory and can put it back on the clipboard for 5 seconds without losing the
  user's earlier clipboard text.
- New debug-console commands: `gpu`, `version`, `vocab`, `test sound`,
  `settings`, `check update`, `open data`, and `quit`, all listed in `help`.

### Privacy

- The temporary recovery copy restores the earlier clipboard only if the user
  has not copied something new in the meantime.
- Update checks can now be turned off entirely from Settings or the
  installer, instead of only being able to change how often they happen.

## [0.1.0-beta.2] - 2026-08-17

### Added

- A Windows installer (`Dictate-Setup-x.y.z.exe`) that installs Dictate
  without needing Python or any manual setup, with an optional GPU
  acceleration component for supported NVIDIA graphics cards.
- A background updater that checks for new releases on launch and every
  24 hours, downloads and verifies them, and asks before installing —
  Dictate never restarts or updates itself without a click.
- Switching to GPU in Settings after a Core-only install now downloads the
  acceleration files automatically instead of silently staying on CPU, with
  live progress on both the activity bar and the Settings status line.
- A "Check for updates" button in Settings, alongside the existing tray
  menu action.

### Fixed

- A microphone that captures no audio at all (muted, disconnected, wrong
  device selected) now shows a clear error instead of silently doing
  nothing.
- The first-time download of a speech model now shows real download
  progress on the activity bar instead of an indefinite spinner.

## [0.1.0-beta.1] - 2026-08-16

### Added

- Local Windows push-to-talk dictation that records from the selected
  microphone and pastes the transcription into the focused app.
- Local faster-whisper transcription with CPU, NVIDIA GPU, and model-size
  controls, plus automatic model sleep when idle.
- A Windows 11-style tray app, activity bar, Settings window, onboarding,
  privacy explanation, and optional startup at sign-in.
- Click-to-record keyboard and mouse bindings, including held combinations for
  dictation and the Settings shortcut.
- Background model warm-up while the user is speaking after the model has
  slept, so most cold-start time is hidden before they release the key.
- Optional paired audio cues for starting and stopping dictation.

### Security

- Audio is transcribed on the PC. Dictate does not upload recordings or
  dictated text to a transcription service.
