# Physical input v1

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->

The WPF UI is the client and the native plugin is the server of `\\.\pipe\ETS2AP_PhysicalInput_v1`. The endpoint accepts either legacy 24-byte frames or timestamped 32-byte frames. Its name remains the same for both formats. A connection uses one format throughout its lifetime.

## Peer identity and lifetime

The server creates a protected pipe for the current user's SID, rejects remote clients, and owns the first pipe instance. It accepts one client at a time only after verifying the client's canonical executable path is the installed `ETS2AP.Ui.exe` and that its user SID matches the native process. The WPF client independently verifies that the server image matches the configured `eurotrucks2.exe` path and that both processes use the same user SID. Path and SID checks identify the expected local processes; they are not a binary-signature check.

The client reports about every 50 ms. Legacy reports expire 250 ms after receipt. Timestamped reports expire 250 ms after the source observation. Missing, stale, malformed, replayed, or disconnected input is unavailable and treated as manual input active. Each new connection starts without an accepted report, and the client resets its sequence to 1.

## Frame layout

All integers are unsigned little-endian. The receiver reads a 12-byte header, then the remaining bytes under the same deadline. Invalid frames and partial-frame timeouts close the connection.

| Offset | Size | Field | Valid value |
|---:|---:|---|---|
| 0 | 4 | magic | ASCII `E2PI` |
| 4 | 2 | version | 1 (legacy) or 2 (timestamped) |
| 6 | 2 | flags | Bit 0 indicates Raw Input availability. Bit 1 indicates manual input. Only version 2 allows bit 2 for desktop session authorization. All other bits are zero. |
| 8 | 4 | frame_size | 24 for version 1, 32 for version 2 |
| 12 | 8 | sequence | Starts at 1 and strictly increases within a connection |
| 20 | 4 or 8 | version-specific | Legacy: four zero bytes. Timestamped: eight-byte source observation time in same-host QPC nanoseconds. |
| 28 | 4 | reserved | Timestamped frames only. Must be zero. |

If bit 0 is clear, bit 1 must be set. An unavailable source cannot claim an idle state. Unknown flags, zero or non-increasing sequence, invalid magic/version/size, nonzero reserved bytes, and a contradictory unavailable-idle frame are rejected.

## Safety semantics

Only the timestamped format can grant consent. A new connection must first send an unauthorized report. Its source observation must strictly follow native peer authentication. A grant requires available Raw Input, no manual input, and both the previous and current observations to be younger than 250 ms. The receiver rejects future observations, regressing source or receiver QPC, and changed flags with an unchanged observation timestamp. Sequence numbers must increase even when resending unchanged input. Repeating an observation cannot extend its validity. Use the original input/focus observation time when creating the frame. The native host checks authorization on commands and scheduler ticks. A stale report, disconnect or cleared authorization bit withholds consent.

The [separate v2 endpoint proposal](physical-input.v2.md) describes a different pipe and flag policy. The timestamped format documented here is selected on the existing authenticated endpoint.

WPF registers Raw Input on its own window and tracks keyboard state by device and virtual key. It processes key up/down events even when ETS2 is not foreground, so losing focus cannot leave a held key latched; device removal clears that device's held keys. Mouse buttons are tracked by device and their releases are also processed while ETS2 is unfocused; device removal clears that device's held buttons. Manual activity is reported to native only while ETS2 is foreground. Mouse movement, XInput, and observed HID activity are included in the manual-input flag. The native DLL does not register Raw Input.

Raw Input registration is only a source-availability claim. It does not prove complete physical-device coverage. Native still requires independent keyboard, XInput, and device-inventory probes; `coverage_validated` remains false until in-game coverage is verified, and unclassified HID devices keep the monitor unhealthy. Engagement requires both desktop authorization and the independent safety checks.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->
<!-- Edited by: OpenAI-Codex_native_readiness -->
