# Euro Truck Simulator 2 Auto Pilot

Autopilot and driver-assistance app for Euro Truck Simulator 2 (Windows 10/11).

**Documentation, Change Log, Wiki and the interactive simulator are on the project website:**

[Project website](https://kingsleyhk0323.github.io/Euro_Truck_Simulator_2_Auto_Pilot/)

## Windows release packages

Download the published Windows app and its matching connector from [GitHub Releases](https://github.com/KingsleyHK0323/Euro_Truck_Simulator_2_Auto_Pilot/releases). Each release provides two assets:

- `ETS2AP_DLL_V<version>.zip` — the matching game connector.
- `ETS2AP_V<version>_x64_en-US.msi` — the Windows Installer package.

The MSI includes the CPython 3.13 x64 embeddable runtime and the Python service modules; users do not need to install Python separately. The runtime's license is installed alongside it. The WPF app starts the status service from its bundled runtime, while automatic ETS2 control remains unavailable.

### v0.0.3 preview

Open the MSI from the [v0.0.3 release](https://github.com/KingsleyHK0323/Euro_Truck_Simulator_2_Auto_Pilot/releases/tag/v0.0.3) with Windows Installer. This version checks connector URLs against the former GitHub repository name. Its **Install connector** button rejects the current download URL.

For a manual installation, close ETS2 and download `ETS2AP_DLL_V0.0.3.zip` from that same release. Run `Get-FileHash .\ETS2AP_DLL_V0.0.3.zip -Algorithm SHA256` in PowerShell in the download folder. The published ZIP digest is `dd7875bfd78e94b04ba1a793679644f91f07709ce545827e5b6a3cb0cee1731c`. After the digest matches, extract `plugins/ets2ap_plugin.dll` and place it in `bin/win_x64/plugins` under your ETS2 installation. Preserve any existing same-name DLL outside the plugins directory first so you can restore it. Start ETS2 and open the desktop app to check telemetry. Automatic driving is disabled in this preview.

### Development build

The development MSI includes the same connector ZIP published separately by the release build. With ETS2 closed, choose **Install or update connector** in Setup. The app checks the bundled ZIP against the version and SHA-256 recorded by Windows Installer, then checks the manifest and DLL before installation. Installation, updating an existing connector and **Remove connector** work offline. Windows may request administrator approval. To update to a newer release, install its MSI first. (Edited by: OpenAI-Codex)

If Setup reports that the installed connector package is missing or failed verification, repair ETS2 Auto Pilot with Windows Installer or reinstall the official MSI for the same app version. Then retry the connector action. (Edited by: OpenAI-Codex)

Setup checks for `bin/win_x64/eurotrucks2.exe` before it creates a missing `plugins` folder. If you select a valid game installation without that folder, **Remove connector** reports that there is nothing to remove. (Edited by: OpenAI-Codex)

If you move ETS2 to another Steam library, the desktop app looks for it again on startup. It keeps a working custom folder and selects a new folder automatically when it finds exactly one installation. If several installations are present and the saved folder is unavailable, choose the one you play in Setup. (Edited by: OpenAI-Codex)

Start ETS2 with the desktop app open, then click **Connect game controls** or press **Ctrl+Shift+F9** while ETS2 is focused. The connector registers steering, throttle and brake through the SCS Input SDK. Existing custom profiles need compatible semantic bindings. A successful registration confirms the device connection only.

With ETS2 focused and unpaused, begin with the steering centered and both pedals released. Turn left, return to center, turn right and return to center. Press and release the accelerator and brake one at a time. The panel compares your input with the steering and pedals ETS2 actually uses. Left steering is positive. **Done** appears when both readings confirm every movement in the current check. If the game only reports raw input, you can inspect the percentages and select **Skip movement check and close**. Local keyboard and controller observations appear separately. Press **Ctrl+Shift+F9** to start again after switching windows or skipping the check. (Edited by: OpenAI-Codex)

If a custom profile shows no response, look for `ETS2AP: registered SCS semantic inputs steering, aforward, abackward` in `game.log.txt`. If it is present, compare the `steering`, `aforward` and `abackward` mixes in that profile’s `controls.sii` with those in a fresh test profile. The [SCS SDK device notes](third_party/scs_sdk/include/scssdk_input_device.h) describe the semantic input references to look for. (Edited by: OpenAI-Codex)

The connector ZIP includes the SCS Telemetry and Input SDK MIT license notice beside the DLL payload.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->

---

Application source code and software are licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE). The project's website content (text and images) is licensed under CC BY-NC-SA 4.0; the website source code is licensed under the PolyForm Noncommercial License 1.0.0. Copyright (c) 2026 Kingsley. See [NOTICE](NOTICE) for third-party notices.

<!-- Edited by: Anthropic-Claude_Code -->
