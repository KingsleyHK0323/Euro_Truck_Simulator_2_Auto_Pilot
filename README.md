# Euro Truck Simulator 2 Auto Pilot

Autopilot and driver-assistance app for Euro Truck Simulator 2 (Windows 10/11).

**Documentation, Change Log, Wiki and the interactive simulator are on the project website:**

[Project website](https://kingsleyhk0323.github.io/Euro_Truck_Simulator_2_Auto_Pilot/)

## Windows release packages

Download the published Windows app and its matching connector from [GitHub Releases](https://github.com/KingsleyHK0323/Euro_Truck_Simulator_2_Auto_Pilot/releases). Each release provides two assets:

- `ETS2AP_DLL_V<version>.zip` — the game connector downloaded by the app from GitHub Releases.
- `ETS2AP_V<version>_x64_en-US.msi` — the Windows Installer package.

The MSI includes the CPython 3.13 x64 embeddable runtime and the Python service modules; users do not need to install Python separately. The runtime's license is installed alongside it. The WPF app starts the status service from its bundled runtime, while automatic ETS2 control remains unavailable.

Install the app by opening the MSI with Windows Installer. With ETS2 closed, use the desktop Setup page to install the connector from the same GitHub Release as the installed app. Start ETS2 with the desktop app open, then click **Connect game controls** or press **Ctrl+Shift+F9** while ETS2 is focused. The connector registers steering, throttle and brake through the SCS Input SDK. Existing custom profiles need compatible semantic bindings. A successful registration confirms the device connection only. (Edited by: OpenAI-Codex)

In development builds with the control readout, keep ETS2 focused and unpaused. Turn left and right, then press and release each pedal. The setup panel shows the input percentages ETS2 reports. Left steering is positive. An unavailable reading means the app has no current value for that input. Select **Done** to close the panel. **Ctrl+Shift+F9** opens it again.

The connector ZIP includes the SCS Telemetry and Input SDK MIT license notice beside the DLL payload.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->

---

Application source code and software are licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE). The project's website content (text and images) is licensed under CC BY-NC-SA 4.0; the website source code is licensed under the PolyForm Noncommercial License 1.0.0. Copyright (c) 2026 Kingsley. See [NOTICE](NOTICE) for third-party notices.

<!-- Edited by: Anthropic-Claude_Code -->
