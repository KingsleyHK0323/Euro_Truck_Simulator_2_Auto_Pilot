<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->
# Game Frame IPC v1

The v1.1 prototype publishes a best-effort D3D11 back-buffer image from the native plugin to WPF. WPF reads this mapping and remains the sole writer of `perception.v1`. Python reads only `perception.v1`. (Edited by: OpenAI-Codex)

## Mapping and snapshot

The mapping is `Local\ETS2AP_GameFrame_v1`, with a single-writer semaphore named `Local\ETS2AP_GameFrame_v1.writer`. Its 43,264-byte prefix contains a 64-byte header and a 160 × 90 RGB24 frame. New writers can expose 780,576 bytes and include a 768 × 320 crop from the same D3D11 readback when the source is at least 960 pixels wide and 540 pixels tall. The format is little-endian and pixels are row-major, top row first. The writer makes the sequence odd before updating either image and publishes the next even value after both are complete. WPF checks the nonzero even sequence before and after copying. The prefix remains usable in an older, shorter mapping. [Signal detail layout](perception.v1.md#optional-signal-detail).

| Offset | Size | Field | Type | Unit | Range / meaning |
|---:|---:|---|---|---|---|
| 0 | 4 | magic | byte[4] | — | ASCII `E2GF` |
| 4 | 2 | version_major | uint16 | — | 1 |
| 6 | 2 | version_minor | uint16 | — | 1 |
| 8 | 4 | header_size | uint32 | bytes | 64 |
| 12 | 4 | flags | uint32 | bitmask | Bit 0 is `FRAME_VALID`; all other bits are zero |
| 16 | 8 | sequence | uint64 | count | Nonzero even for a stable frame; odd while writing |
| 24 | 8 | timestamp_ns | uint64 | ns | Monotonic QPC time when the source back buffer was copied; nonzero and not future |
| 32 | 2 | width | uint16 | pixels | 160 |
| 34 | 2 | height | uint16 | pixels | 90 |
| 36 | 4 | pixel_format | uint32 | enum | 1 = tightly packed RGB24 |
| 40 | 4 | payload_size | uint32 | bytes | 43,200 |
| 44 | 4 | process_id | uint32 | PID | Producing game process, nonzero |
| 48 | 16 | reserved | byte[16] | — | All zero |
| 64 | 43,200 | pixels | byte[43,200] | RGB bytes | Each channel is 0–255 |

**Implementation note:** For a valid frame, the producer obtains the QPC timestamp before scheduling the GPU copy. It is a conservative lower bound for the source frame's GPU-copy timing, not the exact time pixel copying completed. The timestamp alone does not establish focus, the image contents, or when the underlying pixels were rendered. (Edited by: OpenAI-Codex_Source_Code)

WPF accepts v1.1 packets with `FRAME_VALID`, the selected game process ID, known dimensions and pixel format, zero reserved bytes, a stable sequence, and a timestamp no older than 150 ms. A consumer may reuse the same stable snapshot until it becomes stale, but must reject any sequence or timestamp decrease. A missing or invalid mapping, a stale frame, an unknown flag, a future timestamp, or a malformed header makes the native frame unavailable. Consumers must not assume a fixed publication rate.

The v1.0 header reserved bytes 44–63. WPF falls back to foreground window capture when an old connector omits the process ID. A v1.0 desktop also uses its existing fallback when it encounters v1.1. The process ID correlates frames from cooperating game instances. The physical-input pipe verifies its peer independently.

The WPF reader retains the highest accepted source timestamp for its lifetime, including across a closed and reopened mapping. A new mapping may restart its sequence, but a source timestamp earlier than that retained value is rejected. (Edited by: OpenAI-Codex_Source_Code)

## Producer behavior and limits

The native plugin attempts to hook `IDXGISwapChain::Present` in the ETS2 process without a third-party hook library. It obtains the Present vtable entry from a hidden WARP probe swap chain, then captures a visible top-level window owned by the game process. Two D3D11 staging slots use event queries and non-blocking maps; the render path drops a frame when neither slot is ready. Captures are scheduled at no more than 20 Hz. Supported back-buffer formats are 8-bit RGBA/BGRA, with multisampled buffers resolved before readback. Resize or device changes recreate the staging resources.

The hook is best-effort and is not yet validated in the game. It selects the first visible, top-level, at-least-640 × 360 swap chain whose window is the foreground ETS2 window; it does not capture another swap chain until that window is destroyed. It may not see a game swap chain whose DXGI implementation uses a different vtable, and another in-process hook may conflict with the patched Present entry. To keep a retained hook callback from pointing into an unloaded module, the plugin pins its DLL in the game process until that process exits. The pin is taken before hook installation, so even a failed hook setup leaves the DLL loaded for the rest of that game process. The hidden 8 × 8 WARP probe window and swap chain also remain as process-lifetime hook anchors; this avoids destroying an HWND from a different shutdown thread. If its window has been destroyed by its owner thread, a later capture restart fails closed and uses GDI fallback. Stopping capture disables publication and releases the per-game readback resources. It restores the Present slot only while that slot still points directly to this hook. If another hook has wrapped it, this callback can remain in the Present chain as a pass-through until process exit. D3D12, non-RGBA/BGRA formats, hidden/minimized windows, and graphics-device failures produce no native frame. The UI then falls back to its existing GDI desktop capture. The mapping transports pixels only; it does not write game state or inject input.

## Ownership and bridge

The native plugin acquires the named semaphore as the single writer and holds that lease until capture stops; unlike a Windows mutex, the semaphore can be released by the shutdown thread even if initialization occurred on another thread. The mapping DACL grants access only to the current Windows user; if an existing mapping or semaphore has a different owner or DACL, the publisher refuses to use it. WPF opens the mapping read-only and never creates it. WPF validates the header, freshness, and seqlock snapshot, prefers a fresh native frame, and otherwise attempts the GDI fallback. It publishes the chosen image together with its own focus and input observations to `perception.v1`. Python does not read this internal mapping directly.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->
