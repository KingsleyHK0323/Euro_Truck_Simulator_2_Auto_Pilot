<!-- Edited by: OpenAI-Codex (OpenAI-Codex_Responsible: Source_Code) -->
# Native modules

On a back buffer at least 960 pixels wide and 540 pixels tall, the frame publisher samples a 768 × 320 upper-center RGB crop from the same mapped pixels as the 160 × 90 image. It uses the same 1280 × 720 reference coordinates at every supported resolution. Both images share one capture timestamp and one publication. The desktop can read the base image from an older connector. [Signal detail layout](../shared/ipc/perception.v1.md#optional-signal-detail).

The D3D11 frame publisher includes its game process ID in the v1.1 frame header. The desktop uses this ID to match pixels to the selected game window. (Edited by: OpenAI-Codex)

The keyboard sampler treats an all-zero `GetAsyncKeyState` scan as indeterminate because Windows also returns zero for some call failures. Only a high-order key-down bit proves an observable keyboard state; the low-order recently-pressed bit is ignored as unreliable.

This directory contains the Windows x64 telemetry writer, production SCS semantic input-device registration, and a best-effort D3D11 game-frame publisher. `telemetry_core` owns the telemetry IPC layout, conversions, validity groups, seqlock, and shared mapping. `plugin` connects SCS Telemetry SDK callbacks to that core and builds `ets2ap_plugin.dll`; its semantic input device exposes `steering`, `aforward`, and `abackward` mixes without a player-side binding screen. The Present capture prototype publishes a separate read-only-for-WPF `gameframe.v1` mapping; see [its contract](../shared/ipc/gameframe.v1.md) for capture limits and fallback behavior.

`input_core` validates Control.v1 command packets and owns the safe command state machine, 100 ms watchdog expiry logic, neutral re-arm, manual-override latch, output slew limits, and status-packet encoding. The native plugin's `ControlHost` calls `Tick` on an independent 10 ms scheduler and forwards only an engaged, safe snapshot to the semantic input device; all other states are explicitly published as neutral. A braking command cuts applied throttle immediately, throttle stays zero while applied brake remains nonzero, and a lowered steering cap is enforced immediately even when either safety bound exceeds the normal slew rate.

`ControlPipeServer` accepts one local Python client over `\\.\pipe\ETS2AP_Control_v1`, using a current-user DACL, remote-client rejection, first-instance ownership, overlapped I/O, canonical executable-path and SID checks. A dedicated status writer sends state changes and 20 Hz v1.1 capability snapshots with a 20 ms write deadline while the command reader and watchdog run independently. The native core requires both safety claims and local safety gates; telemetry freshness and speed-limit availability are connected. The native input monitor polls XInput and device inventory on the independent 10 ms scheduler and receives WPF Raw Input state over [Physical Input v1](../shared/ipc/physical-input.v1.md). The separate pipe authenticates the installed `ETS2AP.Ui.exe`, accepts 50 ms sequenced reports, and expires them after 250 ms; probe failures, stale reports, disconnects, unclassified HID devices, and unvalidated device coverage keep the monitor fail-closed. Losing monitor health after it was healthy latches a neutral manual override. Physical-device coverage remains unvalidated, so engagement stays blocked. The authenticated physical-input endpoint accepts legacy 24-byte v1 reports without consent, or 32-byte v2 reports carrying the original input/focus observation QPC timestamp. A connection cannot switch frame versions. For v2, flag 0x0004 reports explicit UI consent. Source observations must follow authentication and remain less than 250 ms old; retransmitting a sample cannot extend its lifetime. The first report cannot grant consent. Manual intervention, unavailable input, stale reports or disconnect cannot grant it. The host rechecks consent on each control command and scheduler tick. Legacy reports omit consent. The MSI bundles the CPython 3.13 x64 embeddable runtime under `runtime\` and registers its install root in `HKLM\SOFTWARE\Kingsley\ETS2 Auto Pilot\InstallLocation`. The WPF app starts the Python service and the physical-input client; automatic driving remains unavailable.

The control reader measures its 100 ms frame deadline from the first header read that returns data. It checks the deadline after subsequent reads return, including the last fragment. The physical-input reader uses the same check with a 300 ms deadline shared by its header and payload. The control reader keeps one first-byte read pending across idle polls until data arrives, the service stops, or the status writer fails. Subsequent waits use the original frame deadline. A status write observed to finish after 20 ms ends the connection even if the bytes have already been sent. (Edited by: OpenAI-Codex_Source_Code, OpenAI-Codex_Responsible: Source_Code)

The production input device fails closed to neutral. It accepts only finite, in-range commands stamped by the same monotonic clock and returns neutral when a command is disengaged or older than 100 ms. Its control host enforces the lower of 0.30 and the interpolated steering limit for the current speed. The release has no validated vehicle calibration. The Python Control.v1 client verifies the native process image and user SID, starts each connection with a neutral sequence-1 handshake, validates status frames, and fails closed on incomplete frames or protocol errors. Native telemetry freshness, speed-limit availability and the authenticated UI consent input are connected. The physical-input monitor reports unhealthy until keyboard/XInput/device coverage is validated; unclassified HID devices also keep it unhealthy. Therefore engage remains denied and this transport does not enable automatic driving. Support for the semantic mix names depends on the player's ETS2 controls profile and remains **[VERIFY]** in game. The WPF Engage action remains disabled.

The plugin requests the truck's world placement each frame. Telemetry v1.1 publishes the local observation time at byte 240 so the service can pair a position with a camera frame and a game-side warning. The 240-byte v1.0 prefix remains readable. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

Telemetry v1.2 also dates the three raw and three effective control readings used in connector setup. At frame end, byte 248 carries the earliest of those six callback times if all arrived in this unpaused frame and passed validation. Zero leaves movement confirmation unavailable. The existing per-axis values remain readable by older clients. (Edited by: OpenAI-Codex)

The native control host uses the speed channel observation time and a coherent frame snapshot to evaluate the steering curve on command admission and before publishing engaged output, including scheduler ticks. A new frame alone cannot refresh an old speed. Missing calibration, unavailable or stale speed, or a speed outside the measured interval blocks engaged output on all three axes. Neutral handshakes and status remain available. A tighter limit immediately clamps existing steering on the next publication. Synthetic test curves are injected into the same host logic. The production curve is empty pending measured ETS2 calibration. (Edited by: OpenAI-Codex_native_readiness)

Every SCS `truck` configuration notification starts a new configuration lifetime. The plugin copies the scalar `brand_id` and `id` strings from the SDK. Empty or ambiguous identification leaves the truck ineligible for calibrated output. Under the host's command lock, a configuration change discards the old control session, forces all remaining SDK axis events to neutral and revokes the physical-input connection's UI grant. Telemetry shutdown does the same. A calibration must match both measured IDs and the exact current configuration instance. Even an identically named replacement needs its own verified binding, fresh speed and a new control handshake. These IDs describe the model. Establishing that measurements apply to the actual vehicle setup still requires game evidence. (Edited by: OpenAI-Codex_Responsible: Source_Code; OpenAI-Codex_Source_Code)
The caller must provide a valid, stable span and independently establish that the speed source is trusted and fresh; the helper does not inspect telemetry timestamps.

The wire contract is [telemetry.v1.md](../shared/ipc/telemetry.v1.md). The vendored SDK headers are under `../third_party/scs_sdk/include`; they are not modified by this build.

## Build and test

In a Visual Studio x64 developer environment:

```powershell
cmake -S native -B build/native -G "Visual Studio 17 2022" -A x64
cmake --build build/native --config Release
ctest --test-dir build/native -C Release --output-on-failure
```

Use the corresponding Visual Studio 18 generator for VS 2026. To check Debug, build with `--config Debug` and run CTest with `-C Debug`. The top-level CMake file uses the static MSVC runtime.

## Test framework

`ETS2AP_TEST(Name)` registers a test. Use `CHECK`, `CHECK_EQ`, `CHECK_NE`, and `CHECK_NEAR` for nonfatal assertions. `ETS2AP_TEST_MAIN()` supplies the runner. Test executables accept `--list` and `--filter=<substring>`; the final line reports tests, checks, and failures. A run fails when an assertion or test throws, or when no tests or checks run. CTest runs the framework selftest, telemetry core tests, mapping tests, plugin tests, and Control.v1 input-core tests separately.

`steering_curve_compile_tests.cpp` is compiled as part of `input_core_tests`; its `static_assert` checks run at compile time and do not establish runtime or in-game behavior.

<!-- Edited by: OpenAI-Codex_Source_Code -->

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->

## Physical input v2 draft

The isolated [Physical Input v2 contract](../shared/ipc/physical-input.v2.md) and native codec validate source-observation timestamps and strictly increasing sequences. They are not connected to a pipe or to production control and do not validate device coverage, peer identity, or the shared QPC clock. Existing v1 and all engagement gates remain unchanged.

<!-- Edited by: OpenAI-Codex_native_safety -->

The connection-bound v2 model requires a caller-supplied post-authentication QPC boundary and preserves verified clock and observation high-water marks across reconnects. It cannot authenticate either peer or prove hardware coverage; production integration remains disabled.

<!-- Edited by: OpenAI-Codex_native_safety -->

For command and neutral publications, the packed command and timestamp use release stores, and the callback uses acquire loads inside the revision protocol. The coherent-pair reasoning assumes serialized writers and no revision wrap during a read. This does not make neutralization or shutdown atomic with an in-flight callback, and the syntax check is not native concurrency or game validation.

<!-- Edited by: OpenAI-Codex_Source_Code -->
On each control command, the plugin checks whether the foreground window belongs to its host process. Both this check and the client's focus flag must agree to permit engagement. A foreground change alone does not trigger an asynchronous notification. (Edited by: OpenAI-Codex_native_readiness)

## Game control setup

Install the matching connector from the desktop app and restart ETS2. When the game loads the plugin, the SCS input SDK registers three floating-point inputs automatically. In a compatible controls profile, the game maps `steering` to the steering axis, `aforward` to the accelerator and `abackward` to the service brake. These inputs use the SCS semantical device type. It has no binding screen. Existing keyboard, wheel and controller settings remain in the player's profile. [SCS SDK input device types](../third_party/scs_sdk/include/scssdk_input_device.h) · [ETS2LA driving control reference](https://github.com/ETS2LA/controller/blob/main/docs/CONTROLS.md#driving)

Look for `ETS2AP: registered SCS semantic inputs steering, aforward, abackward` in the game's `game.log.txt` after startup. This confirms that ETS2 accepted device registration. The active profile and game version still determine which inputs the game consumes. Registration does not grant driving consent or validate manual takeover. (Edited by: OpenAI-Codex_native_readiness)

The SDK logs activity changes as `ETS2AP: SCS input device active` and `ETS2AP: SCS input device inactive`. They indicate whether the game enabled event processing for the device at the time of the callback. Neither event confirms an axis was consumed by the truck.

For pending control-pipe and physical-input server operations, an unexpected event wait result fails the frame even if the operation later completes normally. The worker requests cancellation on the original handle and OVERLAPPED, and keeps the event, buffer and operation alive until completion. If the blocking result query fails while Windows still reports the operation pending, the worker polls completion at 25 ms intervals without starting another operation. Driver completion can outlast the frame deadline and delay shutdown indefinitely. (Edited by: OpenAI-Codex_driver_authorization)
The native input monitor compares the occupied XInput slot mask and the counts of Raw Input keyboards, mice and HID devices at successive hardware polls. It derives the counts from the entries Windows actually returns. A changed inventory or a transition into or out of incomplete hardware sampling invalidates the current desktop input connection. The host treats that observation as manual intervention and requires a new authenticated report session before accepting a new driving grant. Startup clears prior consent and uses the first snapshot as a baseline. No device handles or persistent identifiers are included in status messages. Changes that happen entirely between polls, same-class replacements with unchanged counts, and replacements in the same XInput slot can go undetected. No hardware coverage claim is derived from these observations. (Edited by: OpenAI-Codex_native_readiness)
Each input SDK frame captures one command, its original QPC timestamp and the current neutralization generation. Every axis callback checks the original 100 ms deadline. A clock failure, clock rollback, or intervening neutralization latches the remainder of the frame to zero. Ordinary command updates become visible on the next frame. (Edited by: OpenAI-Codex_native_readiness)
An SDK device deactivation invalidates the activity identifier attached to published commands and cached frame events. A rapid off/on transition changes that identifier even when it falls between native host polls. On observing the transition, the host invalidates the physical-input consent connection and treats it as a manual intervention. Driving then requires a new trusted consent report, a healthy neutral rearm and a new command. (Edited by: OpenAI-Codex_native_readiness)
Every SDK registration starts inactive. Only an explicit SDK activity notification can enable the device. Neutral handshakes work while waiting. The game must deliver the activity notification for this path to support driving; this requires verification in ETS2 on initial registration and restart. (Edited by: OpenAI-Codex_native_readiness)
