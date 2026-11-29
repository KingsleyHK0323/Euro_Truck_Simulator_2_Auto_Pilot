# Physical input v2

<!-- Edited by: OpenAI-Codex_native_safety -->

Status: draft protocol and isolated native model only. No v2 pipe is created,
no v2 client or server is connected, and this work does not authorize engagement.
The existing [physical-input endpoint](physical-input.v1.md) has its own
timestamped 32-byte consent frame on the v1 pipe name. This document describes
the separate v2 pipe name and its isolated model. Legacy observations cannot
establish timestamped consent.

<!-- Edited by: OpenAI-Codex_native_readiness -->

## Peer identity and observation clock

The future WPF client connects to a separately created local byte-stream pipe,
`\\.\pipe\ETS2AP_PhysicalInput_v2`. Before either peer accepts observations,
the server must authenticate the installed UI executable and same-user SID, and
the UI must independently authenticate the configured game executable and its
same-user SID. The pipe must reject remote clients and protect first-instance
ownership, as required by v1. These checks establish expected local process
identity; they are not binary-signature verification.

The UI Dispatcher must record `observed_qpc_ns` when it actually samples and
constructs the physical-input observation. A background pipe worker, send,
retransmission, or reconnect must not refresh that timestamp. The producer and
consumer must independently establish the same local QueryPerformanceCounter
(QPC) time domain and convert ticks to unsigned nanoseconds without overflow,
using compatible origins, frequency, and rounding. If any of these conditions
or the clock read cannot be established, the observation is unavailable. A flag
inside the frame or a fresh receipt time cannot prove clock identity.

The timestamp proves when the application snapshot was produced, not that all
hardware is covered, all queued input events were processed, or a real manual
takeover was detected. The existing independent input-monitor and control gates
must remain fail-closed until separately implemented and validated.

## Frame layout

Each frame is exactly 32 bytes. Integers are unsigned little-endian; the 64-bit
fields at offsets 12 and 20 are unaligned and must be decoded bytewise or by an
equally safe unaligned operation. A partial frame, timeout, or invalid frame must
close the future connection and leave input unavailable and manual input active.

| Offset | Size | Field | Valid value |
|---:|---:|---|---|
| 0 | 4 | magic | ASCII `E2PI` |
| 4 | 2 | version | 2 |
| 6 | 2 | flags | Bit 0: Raw Input source available; bit 1: manual input active; all other bits zero |
| 8 | 4 | frame_size | 32 |
| 12 | 8 | sequence | Nonzero and strictly increasing within the connection |
| 20 | 8 | observed_qpc_ns | Nonzero source observation time in the verified shared QPC nanosecond domain |
| 28 | 4 | reserved | 0 |

If source availability is clear, manual input active must be set. The first
sequence may be any nonzero value; sequence rollover is forbidden and requires a
new authenticated connection. A new connection begins unavailable with no
accepted observation or prior sequence. Each observed timestamp must be at least
the previous accepted observed timestamp for that connection. Equal timestamps
may be retransmitted with a strictly greater sequence, but cannot extend expiry.
The decoder's prior sequence and prior observation time must either both be zero
for an initial state or both be nonzero; an inconsistent prior state is rejected.
For equal observation timestamps, the availability and manual-input flags must
also be identical. A changed flag represents a new observation and must carry a
strictly later timestamp; otherwise the connection fails closed.

For a consumer QPC time `now`, an observation is fresh only when the clock domain
is verified, `0 < observed_qpc_ns <= now`, and
`now - observed_qpc_ns < 250,000,000`. Compare before subtracting to avoid
unsigned wraparound. Zero, future, regressed, exactly 250 ms old, older,
malformed, replayed, or unverified-clock observations fail closed. A loss of
clock verification or a regressed consumer clock invalidates the connection;
an expired report must not become valid again without a new observation.
Freshness must also be rechecked when no new frame arrives.

## Shared synthetic fixture

The following synthetic frame uses flags `3`, sequence
`0x0102030405060708`, and observed time `0x1122334455667788`. A decoder using a
verified common clock and `now = observed_qpc_ns + 1` must accept it and recover
those exact values. It is a byte-order fixture, not a game observation.

```text
45 32 50 49 02 00 03 00 20 00 00 00 08 07 06 05
04 03 02 01 88 77 66 55 44 33 22 11 00 00 00 00
```

## Native model boundary

`native/plugin/include/ets2ap/plugin/physical_input_v2.h` contains a pure codec
and an isolated connection-state model. A rejected decode resets its output to
unavailable/manual-active. The model closes its logical connection on an invalid
frame, clock regression, or unverified clock; expiry is measured from the source
observation, never the packet's receipt time. The model is not thread-safe and
does not implement transport, peer authentication, QPC proof, device coverage,
or an actuator. Future integration must serialize access, perform independent
identity and clock checks, and preserve all current fail-closed gates.

`PhysicalInputV2State` is a low-level validator and does not by itself establish
that an observation was made after the current connection was authenticated.
It must not be connected to production by itself. A future integration must use
`ConnectionBoundPhysicalInputV2State` or an independently reviewed equivalent:
record the local shared-QPC time after peer authentication and require every
accepted source observation to be strictly later than that connection time.
Equality is rejected because equal converted timestamps do not prove ordering.
The peer and clock booleans supplied to the model are caller assertions, not
identity checks or proof of a common clock.

The connection-bound model retains the greatest verified local QPC time and
accepted observation time across `Disconnect` and reconnect. It records verified
times even when a frame is malformed or `Snapshot` is called while disconnected;
an unverified time cannot raise the trusted high-water mark. Reconnect time must
not precede those marks. This protection applies only while the same model
instance is retained and cannot detect a clock regression that was never observed;
future integration must preserve the instance across reconnects and fail closed
if it cannot establish clock continuity. It must not automatically restore
engagement after reconnect.
The connection-bound state is neither copyable nor movable to prevent accidental
high-water rollback by copying an older object. Constructing a new instance can
still discard the history, so object lifetime remains an integration requirement.

The stateless decoder receives previous sequence and observation time but not the
previous flags, so it cannot independently enforce identical flags on equal-time
retransmission. The state model enforces that rule; future integration must not
use the stateless decoder alone as a complete connection-safety decision.
