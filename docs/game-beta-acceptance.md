# ETS2 public beta acceptance

Record the candidate commit, installer and connector SHA-256, ETS2 build, Windows version, input device, bindings and game profile used for each result. Run on an authorized game test host with a separate test profile. Leave an untested device or configuration explicitly unverified.

In the Release workflow's Windows `package` job, copy the two `SHA-256` log lines for the named MSI and connector ZIP. The connector check installs that ZIP twice into a temporary ETS2 directory, compares the installed plugin with the DLL from the same build, and verifies removal while preserving an unrelated plugin. The game checks below still require ETS2. (Edited by: OpenAI-Codex_Source_Code)

The same job starts the installed desktop and observes its bundled Python process. On a host without ETS2 the window must display a service-reported game or telemetry error. The job checks that closing the window ends the service before removing the MSI.

To check a real MSI upgrade, dispatch **Release** on `Source_Code` with the existing `version` input set to `Unreleased/0.0.4` (or another numeric MSI version above 0.0.3). This uses the Unreleased notes and produces preview artifacts only. The Windows job downloads the pinned v0.0.3 release MSI into runner temp, checks its SHA-256, installs it, then installs the candidate over it. Record both ProductCodes and their Windows Installer states before and after the upgrade. The normal installed desktop and offline connector checks then run against the upgraded installation. The default `Unreleased` preview and stable tag builds use a clean installation. (Edited by: OpenAI-Codex_Responsible: Source_Code; OpenAI-Codex_Source_Code)

For the bundled connector, record the installed helper's result on the same Windows host with release downloads unavailable. Check first install, repeated install, replacement of a different same-name DLL with a recoverable backup, and removal from the synthetic game folder. The installed bytes must match the native build. A damaged archive, an incorrect digest or a mismatched version must leave the existing plugin intact. (Edited by: OpenAI-Codex)

For MSI upgrades, record the baseline and candidate EXE and DLL file versions. The packaged desktop uses PE file version `1.major.minor.patch` and retains the release product version. The package job compares the installed desktop, bundled .NET runtime, Python runtime and service files with the packaging inputs by SHA-256. If installation fails, consult the job's filtered product and component diagnostics. Verbose MSI logs stay in the hosted machine's private temporary directory. (Edited by: OpenAI-Codex_Responsible: Source_Code; OpenAI-Codex_Source_Code)

The v0.0.3 publish command omitted the desktop version. The upgrade check records the actual file versions from both builds because Windows Installer compares component key files independently of the MSI product version. The package retains the WiX default early removal schedule. [Windows Installer file replacement](https://learn.microsoft.com/en-us/windows/win32/msi/replacing-existing-files) · [WiX major upgrade scheduling](https://docs.firegiant.com/wix/schema/wxs/majorupgrade/#schedule)

With the desktop app open, start the configured ETS2 installation. Click **Connect game controls** or press Ctrl+Shift+F9 with the game focused. Record the registration message and separately verify steering direction, throttle, brake and manual takeover in the game's controls screen. Repeat after a game restart and with the connector removed. Record windowed and exclusive-fullscreen results separately. (Edited by: OpenAI-Codex)

In an unpaused stationary test drive, compare the setup panel with the controls you move. Left and right steering should have opposite signs, with positive values for left. Press and release each pedal individually. Record a measured zero as zero and an unavailable value as unknown. Pause the game and check that the display clears. Use **Done** to dismiss the panel and **Ctrl+Shift+F9** to reopen it. ETS2 can combine physical and injected inputs in these readings. Verify physical takeover separately for each device.

In the same session, record the Windows input observation alongside the three game readings. Check key press and release, a connected idle controller, controller movement, and unplugging the controller while it is idle. An unclassified HID report shows that Windows delivered an event. Confirm the wheel and pedal assignments separately in ETS2. After reconnecting a device, check that the previous assist request cannot restore control. (Edited by: OpenAI-Codex)

The setup action only connects the input device. Keep setup separate from authorizing steering or setting a target speed. ETS2LA uses separate Assist and SET actions for these driving functions. See the [ETS2LA input guide](https://docs.ets2la.com/docs/Inputs%20and%20Settings/UserInput/) and its [controller input mappings](https://github.com/ETS2LA/controller/blob/main/docs/CONTROLS.md#driving).

| Check | Required observation |
| --- | --- |
| Install and start | Windows Installer installs the app. ETS2 loads the matching connector DLL. The desktop app identifies the game and shows changing telemetry in the test drive. |
| Input coverage | With each supported device, observe actual steering, throttle, brake, key release and unplug events. An unsupported or missing device blocks engagement. |
| Steering calibration | For each supported truck configuration, retain the measured speed range and steering limits with the recorded game response. Verify the limits across that range and verify that missing calibration or a speed outside the calibrated range keeps steering and pedals neutral. |
| Perception | Compare captured frames against independent labels for a clear lane, stopped traffic, bends, low light and obstructed views. Record false-clear and unknown results using the [frame evaluation procedure](front-clear-evaluation.md). |
| Explicit engagement | Without a player request, controls stay neutral. With fresh validated inputs and a player request, record both the acknowledged native state and the actual steering and pedal response in the simulator. |
| Takeover and loss | Exercise manual input, focus loss, pause, stale capture, and service or connector disconnect independently. Capture the time from each event to neutral output and the observed game response. |
| Restart | After reconnecting or restarting ETS2, verify that control stays neutral until a new explicit request. Verify telemetry recovers and that an old request cannot re-engage. |

Keep the results with the candidate's exact identity. Remote package installation and synthetic control tests are recorded separately. Publish a stable numeric tag only after the target functionality has passed its game checks. Verify the public release has both versioned assets, a nonempty tag, `draft=false` and `prerelease=false`.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->
