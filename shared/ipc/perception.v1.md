# Perception IPC v1

Status: v1.0 draft. The WPF app publishes a best-effort image of the ETS2 client area and input/focus observations; Python reads the mapping. The mapping is local to the Windows session and is not game memory access. It does not establish that any detector is accurate or that automatic control is safe.

## Mapping and snapshot

The mapping name is `Local\ETS2AP_Perception_v1`. Its 43,264-byte prefix contains a 64-byte header and a 160 × 90 RGB24 image. New writers can expose 780,576 bytes to include the optional signal detail below. All integers are little-endian. The aligned sequence at offset 16 is odd during writing. The writer publishes the next even value after writing both images. The reader accepts a copy only when both sequence reads are equal, even and nonzero. It retries for up to 10 ms. A frame must be no older than 150 ms.

| Offset | Size | Field | Type | Unit | Range / meaning |
|---:|---:|---|---|---|---|
| 0 | 4 | magic | byte[4] | — | ASCII `E2PF` |
| 4 | 2 | version_major | uint16 | — | 1 |
| 6 | 2 | version_minor | uint16 | — | 0 |
| 8 | 4 | header_size | uint32 | bytes | 64 |
| 12 | 4 | flags | uint32 | bitmask | Only bits 0–3 are defined; all other bits are zero |
| 16 | 8 | sequence | uint64 | count | Stable snapshots are nonzero, even, and strictly increasing; odd means write in progress |
| 24 | 8 | timestamp_ns | uint64 | ns | Monotonic QPC nanoseconds; nonzero, not future, age ≤150 ms |
| 32 | 2 | width | uint16 | pixels | 160 |
| 34 | 2 | height | uint16 | pixels | 90 |
| 36 | 4 | pixel_format | uint32 | enum | 1 = tightly packed RGB24, top row first |
| 40 | 4 | payload_size | uint32 | bytes | 43,200 |
| 44 | 20 | reserved | byte[20] | — | All zero |
| 64 | 43,200 | pixels | byte[43,200] | RGB bytes | Row-major R, G, B; each component 0–255 |

Flags are:

| Bit | Name | Meaning |
|---:|---|---|
| 0 | GAME_FOCUSED | The ETS2 top-level window is the foreground window at capture time |
| 1 | INPUT_MONITOR_HEALTHY | False until physical-device coverage is validated. Raw Input registration and XInput API availability alone do not prove that every wheel, pedal, remapper, or input path is covered |
| 2 | MANUAL_INPUT_ACTIVE | A monitored keyboard, mouse, XInput, or changed Raw HID report was observed during the current 250 ms activity window, or a monitored button remains held |
| 3 | FRAME_VALID | The game window was focused and either a fresh native game frame or a GDI desktop capture succeeded |

The focus flag records the UI tick's foreground observation; it does not prove that a reused native image was captured while the game was focused. (Edited by: OpenAI-Codex_Source_Code)

**Implementation note:** After a background-to-foreground transition, an earlier buffered native image can be published with `GAME_FOCUSED` based on the later UI tick. The flag alone does not establish that image's capture-time focus and must not be treated as validated capture-time focus evidence for production control. (Edited by: OpenAI-Codex_Source_Code)

The producer publishes at approximately 20 Hz; consumers must use timestamps and must not assume a fixed rate. Failed capture publishes a frame with `FRAME_VALID` clear. Loss of the producer, invalid header, stale/future timestamp, repeated sequence, unknown flags, or nonzero reserved bytes means the frame is unavailable and all dependent control outputs must be neutral.

For a valid native image, `timestamp_ns` is the validated `gameframe.v1` source timestamp, including when a stable native sequence is reread. For GDI fallback or an invalid frame, it is the UI tick start time. Consumers must check freshness at the time of use because an accepted image can age during publication or transport. The image timestamp does not prove focus when an earlier native image was captured, independently timestamp physical-input observations, or establish telemetry freshness. (Edited by: OpenAI-Codex_Source_Code)

The image is either a 160 × 90 downsampled native D3D11 back-buffer frame from [gameframe v1](gameframe.v1.md), or a GDI desktop capture of the ETS2 client rectangle when a fresh native frame is unavailable. Neither source is an SDK camera feed. Exclusive-fullscreen, overlays, capture permissions, DPI scaling, DXGI hook compatibility, and other display modes may affect or prevent capture and require runtime verification. Pixel contents are untrusted observations. The current lane-marking estimator is a development prototype; its lane confidence is not a validated road/lane classification. The front-clear heuristic is unvalidated and is disabled by default. It must not authorize control until a detector is validated against representative gameplay and failure cases.

The mapping is created by the WPF app and opened read-only by Python; a missing mapping is never created by the reader. Access is limited to the current Windows user session. The named mutex `Local\ETS2AP_Perception_v1.lock` serializes the producer's writes; readers use the sequence counter and do not wait on the mutex. The current WPF implementation deliberately leaves INPUT_MONITOR_HEALTHY clear because it does not establish calibrated coverage for physical wheel and pedal devices. An unclassified HID report also keeps the monitor unavailable for the process lifetime.

## Optional signal detail

Both game-frame and perception mappings use this independently versioned trailer after their original headers and images. Offsets in the table are absolute byte offsets from the start of either mapping.

| Offset | Bytes | Field | Required value |
|---:|---:|---|---|
| 43,264 | 4 | Magic | ASCII `E2SD` |
| 43,268 | 2 + 2 | Major, minor | uint16 values 1 and 0 |
| 43,272 | 8 | Parent sequence | Same nonzero even sequence as this mapping's prefix |
| 43,280 | 8 | Capture time | Same nonzero QPC nanoseconds as the prefix |
| 43,288 | 2 + 2 | Width, height | uint16 values 768 and 320 |
| 43,292 | 4 | Payload size | 737,280 bytes |
| 43,296 | 737,280 | Pixels | Packed RGB24, top row first |

The upper-center crop covers columns 256–1023 and rows 32–351 on a 1280 × 720 reference image. For reference coordinate `x` and source width `w`, the source column is `floor((2*x+1)*w/2560)`. Use the same formula for rows with the source height and divisor 1440. Both images come from one capture. Each writer uses its own parent sequence. WPF retains the original capture time when forwarding native pixels.

The current writers can populate the crop from source images as small as 960 × 540. At that size some adjacent reference pixels sample the same source pixel. Readers use the same trailer layout, parent sequence and timestamp checks at every resolution. (Edited by: OpenAI-Codex)

A writer with no detail clears the trailer header before publishing the even sequence. A short mapping, unknown trailer version, inconsistent dimensions, sequence or capture time leaves detail unavailable. Readers can still use a valid base image. Perception readers require both `FRAME_VALID` and `GAME_FOCUSED` before copying detail. Readers of the original format can map just the prefix. Windows exposes committed memory by page, so readable bytes alone do not establish valid image contents. Game input and a green or clear signal cannot be inferred from an absent crop.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex -->

## Safety use

Python derives its control candidate from fresh telemetry and a fresh, valid frame. It sends `PERCEPTION_READY`, `GAME_FOCUSED`, `INPUT_MONITOR_HEALTHY`, `FRONT_CLEAR`, and `MANUAL_INPUT_ACTIVE` claims in Control.v1.1 only when corresponding evidence passes its checks. The native receiver independently requires the Control.v1.1 capability and safety claims, its local telemetry/speed-limit gates, and its manual-input latch. A WPF health flag does not prove the input monitor covers the player's wheel; hardware coverage and focus/capture behavior remain unverified. Automatic control remains disabled until the front detector and manual-input path have been validated; the shipped runtime uses `front_detector_validated = false`.

This channel is observational only. It does not write to ETS2, change game bindings, or inject input.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->
