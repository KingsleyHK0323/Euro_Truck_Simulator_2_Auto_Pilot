# Control Transport Generation and UI Presentation Candidate

Status: design candidate only. This document does not change production behavior and does not establish Windows, WPF, or game safety.

## Current source boundaries

- ControlClient accepts an injected pipe provider through connect, verify, read, write, and close methods. The interface has no stable provider identity or generation token. A status frame is assembled through several read calls, while writes may be divided into chunks.
- The Windows provider stores a mutable handle on the transport instance. Its overlapped helper consults that field during submission, cancellation, and completion, then closes the event in a finally path. A Python call returning or raising does not by itself prove that a native operation is terminal or that the consumer has copied its bytes.
- MainWindow already filters service events by UI epoch, connection generation, and sequence. It still updates several WPF controls in sequence. RecordStatus and ApplyExpiredStatus can raise a live-region event before all those controls have been updated. CopyStatus currently reads the controls rather than a committed immutable presentation record.
- TelemetryPresentationModel is isolated and incomplete for live use. It must not replace MainWindow's version agreement, error-code, freshness, and required-speed rules without bringing those rules into the same decision.

## Control transport contract

Use an immutable TransportGeneration reserved before any provider I/O. It contains a monotonically increasing client generation, a stable provider identity, and an immutable provider handle lease. The state machine is CONNECTING, ACTIVE, CLOSING, PENDING, UNKNOWN, or DRAINED. State changes and reference counts use one lock; no provider or Win32 call runs while that lock is held.

A second connect on the same client is rejected before provider I/O while another connect is CONNECTING or the client is ACTIVE. Connect reserves its generation first, then performs provider connect, identity verification, and the neutral handshake using that generation. It publishes ACTIVE only if the token is still current after the handshake. A late connect may retire only its own returned handle lease; it cannot publish, handshake on, or close a newer generation.

Each send_command call acquires one FrameLease for the complete encoded command, including every partial write. Each read_status call acquires one FrameLease before the first header byte and uses it for the entire header and body, including every read_exact chunk and any internal worker. The provider receives that same lease for each operation. A generation change or close prevents later chunks from switching to a new handle. Status publication checks the captured generation again; a late old read may return to its caller, but it cannot update the new owner's status. Status reads and neutral writes may overlap on one ACTIVE generation; command ordering remains serialized and sequence numbers are reserved before I/O.

Provider identity is an explicit contract, not Python wrapper identity. Equal identity keys must designate the same underlying backend endpoint for the lifetime of outstanding operations; arbitrary wrappers and renamed endpoints cannot be inferred safely. The Windows provider supplies a canonical endpoint key. An injected provider without a trustworthy key must use one conservative exclusive unknown-provider slot or be rejected. Compatibility for existing providers that do not implement the lease API needs a deliberate adapter policy; a wrapper object identity is insufficient.

## Native operation retirement

Every operation record strongly holds the captured handle lease, buffer, OVERLAPPED, event, operation direction, submission state, Python API-call references, and any read-consumer reference. CreateEvent quota is reserved before the native call. The read consumer reference remains held until the bytes have been copied out of the ctypes buffer. A write-frame lease spans all chunks.

DRAINED requires all of the following: no Python submit, wait, cancel, or result call remains in flight; completion is confirmed using the same captured handle and OVERLAPPED; any read consumer has finished copying; and the event close succeeded. A signaled event alone and CancelIoEx returning success are not terminal proof.

A nonblocking GetOverlappedResult result of ERROR_IO_INCOMPLETE is pending. A confirmed successful result or a vetted terminal cancellation result may retire the operation. WAIT_FAILED, an unclassified result, a failed or interrupted close, and any BaseException after submission retain the record and its resource credits as UNKNOWN until safe terminal evidence exists. BaseException is re-raised after references are preserved. A numeric event handle whose close result is unknown is never blindly retried because the value may have been reused. A failed file-handle close keeps the endpoint lease unavailable.

Close invalidates the generation before accepting more frames. It does not close the file handle while any API reference, native operation, or consumer remains. Retirement may perform a fixed number of nonblocking probes per call and return PENDING or UNKNOWN. Any deadline limits planned probe attempts only; a blocked FFI call, scheduler delay, or lock acquisition means no hard wall-clock return guarantee. PENDING or UNKNOWN keeps the endpoint unavailable for reconnect. Cancellation success never releases quota by itself.

## Bounded resource policy

The proposed initial limits are at most two submitted operations per endpoint (one read and one write), eight operation/event records across the service interpreter, and 4096 bytes of tracked ctypes buffers. Count the actual allocation using ctypes.sizeof; a byte-string write buffer can include a trailing NUL. Track record and event slots separately from buffer bytes. These are tracked-resource ceilings, not an RSS guarantee. Unknown records keep their credits. When any cap is exhausted, refuse new native submissions before CreateEvent or ReadFile/WriteFile.

A module registry covers all sessions and generations using this service interpreter. It does not cover a second interpreter or process. If those can coexist against the same endpoint, an OS-level shared broker is required before claiming a process-wide cap. A global cap can also reduce availability for unrelated endpoints when one endpoint is quarantined; that tradeoff needs approval.

## UI presentation contract

Route status callbacks, both expiry timers, process exit, restart, close, and Copy requests through one bounded UI event ingress and one drain routine. Never mutate presentation controls directly from a callback or nested message pump. Keep FIFO ordering across lifecycle barriers; do not coalesce across start, disconnect, close, token fault, or generation changes.

Use a capacity of 64 pending events. Overflow immediately latches a presentation fault and invalidates the committed token; reject further positive status events, clear the view and refuse Copy on the next UI drain, then require a new trusted service epoch before resuming. Do not silently drop an event and continue using the old view. Queue capacity bounds event count; the parser's existing frame limit bounds each source message, but the queue is not an exact process-memory or RSS limit.

The committed PresentationSnapshot is immutable and carries window/service epoch, connection generation, sequence, negotiated-version agreement, one trusted clock observation, service report, filtered telemetry, navigation, perception, and control presentation. Compute it completely before publishing its reference. WPF controls render only that snapshot; Copy uses the same committed snapshot and never reads TextBlock values. Copy is a queued action: when processed it samples the clock again, revalidates epoch/generation/fault state and freshness, and builds its text from a filtered snapshot. Reentrant Copy requests are queued for later processing.

Close, epoch change, process exit, queue overflow, and token fault increment a synchronous invalidation revision so pending status and Copy work becomes logically invalid immediately. The dispatcher clears visible controls on the next drain; this is not a hard real-time visual clear. Check the revision immediately before clipboard write. The clipboard operation itself can pump OLE messages; a close after that final check cannot retract a write already in progress. The chosen contract must define Copy as linearized at that final check, or require a stronger platform mechanism.

Raise UI Automation live-region announcements only after all controls have been assigned from the committed snapshot. This prevents an announcement from intentionally exposing a halfway-updated report. It does not guarantee that external UI Automation clients cannot inspect individual dependency properties during rendering. Data publication, a C# lock, and Dispatcher.DisableProcessing do not prove physical WPF or UIA atomicity.

Preserve the existing decisions: the status envelope limit is 1 second; telemetry snapshot age is at most 250 ms; perception frame age is at most 150 ms; clock zero, regression, and sampling exceptions latch across disconnects for the window lifetime. Preserve version mismatch withholding, and the current TELEMETRY_UNAVAILABLE, TELEMETRY_STALE, and GAME_NOT_RUNNING rules. CONTROL_UNAVAILABLE alone does not invalidate otherwise fresh telemetry. The live decision also requires SpeedMps before treating telemetry as fresh; optional speed-limit and distance values remain independently nullable. Unknown error-code behavior must remain as MainWindow currently defines until its policy is separately reviewed. The isolated model must be extended to match these rules before integration.

## Implementation scope

A production change would touch python/ets2ap/control_client.py and python/ets2ap/ui_server.py, add a shared Python lifecycle module, add ui/UiPresentationState.cs, integrate MainWindow.xaml.cs and UiPipeClient.cs, extend the existing Python and UI synthetic checks, and update the Python/UI READMEs and Change Log. Do not apply only the model or only a native helper: frame leases, transport retirement, UI epoch handling, Copy, and queue overflow form one safety contract.

## Required verification before production use

1. Direct fake-provider checks: simultaneous connect reservation, late connect after close, stale read cleanup after a new generation, a full status frame across chunk boundaries, same-client concurrent close, shared provider identity, wrapper aliases, and command sequence reservation.
2. Fake-kernel checks: synchronous completion; pending completion; CancelIoEx success or failure followed by terminal and pending results; ERROR_IO_INCOMPLETE; confirmed cancellation; WAIT_FAILED; unknown GOR errors; BaseException around every FFI boundary; close failure or ambiguous close; delayed read copying; handle-value reuse; and quota exhaustion. Every worker uses a gate released in finally and a bounded join. These checks cannot establish real Win32 behavior.
3. Direct UI-state checks: old epoch/generation/sequence rejection; all freshness boundaries; version and error-code parity; clock rollback; Copy after expiry; reentrant Copy; close or process-exit invalidation during a nested dispatcher pump; event-queue capacity and overflow; live-region notification after commit; and preservation of negative/manual-input rules.
4. Separately review actual Windows 10/11 named-pipe behavior for the chosen completion statuses and close timing, then perform WPF/UI Automation acceptance. No such Windows, WPF, or game verification is claimed here.

## Decisions needed before implementation

- Approve a provider identity/lease API and the fail-closed compatibility policy for injected providers.
- Approve the proposed operation, event, and tracked-buffer limits and the availability cost when global quota is exhausted.
- Confirm the one-interpreter deployment assumption or require an OS-level cross-interpreter broker.
- Define whether Copy is valid at its final pre-clipboard token check when close arrives during the clipboard operation.
- Approve the 64-event ingress cap and the rule that overflow disconnects or invalidates until a new trusted service epoch.

Edited by: OpenAI-Codex_Responsible: Source_Code

## Review correction and isolated model

The earlier eight-record/4096-byte proposal above is superseded. The current
isolated model proposes one live generation per shared coordinator, one read
slot, one write slot, two operation/event slots total, and 513 tracked buffer
bytes: 256 bytes for a maximum read allocation plus 257 bytes for a maximum
bytes-based write allocation. A generation is rejected if an unknown event
quarantine prevents reserving the complete read/write capacity. This is a
tracked allocation budget, not an RSS bound; Python records, ctypes objects,
native handles, and temporary copies require separate accounting.

python/tests/transport_generation_candidate.py and its first probe are
superseded drafts with known lifecycle and probe defects. The current
transport_generation_candidate_v3.py model uses one-shot client-connect,
frame-call, event-create, native API, consumer, event-close, and handle-close
tokens. The client-connect lease spans the full ControlClient.connect() path,
including provider connect, server verification, and handshake, so a close
cannot retire its handle while that method is still running. A frame lease
spans the outer read/write method through its Python cleanup. Each operation
token carries one captured handle cookie and unique event and OVERLAPPED
cookies. Cancel and query calls have separate tokens; cancel requests and wait
signals do not establish completion, and a submit that returns pending after
retirement requires a cancel attempt after submit returns. Terminal evidence is
accepted only when tied to the exact operation API token, captured handle,
event cookie, and OVERLAPPED cookie.

This is an executable pure-data model, not an adapter or production repair.
Its thirteen direct synthetic-check sections validate model transitions only. The probe
checks connect publication gates, a full 64-byte neutral handshake across partial
writes, delayed pre-submit cancellation ordering, mismatched event-creation
quarantine, and retirement after unknown native I/O. The model validates a
codec-shaped packet and caller-supplied byte counts, but peer verification and
actual provider delivery remain synthetic reports. Unknown I/O marks the
generation RETIRING under the model lock and blocks new submissions. A
coordinator instance enforces its own single-generation cap; the model does not
provide an interpreter-wide singleton. Production would need every controlled
client and provider to share one trusted broker and a canonical provider
identity. Unknown provider identity is exclusive within that broker. Multiple
coordinators, another interpreter/process, wrapper aliases with inaccurate
identity, third-party hidden asynchronous work, or an owner that disappears
without close remain outside the proof. An unknown event quarantine can block
all new generations; unknown file-handle close retains endpoint ownership.
Neither outcome has a bounded recovery or hard close deadline. At normal
process shutdown, waiting for unresolved native work could wait indefinitely.

The model stores integer handle cookies and identity tokens only; it does not
hold real HANDLE, OVERLAPPED, event, buffer, or provider objects. A numeric
HANDLE value is not proof of an OS object's identity. A real adapter must hold
the actual resources strongly until every submit/cancel/wait/result call,
consumer copy, and close call exits, and must use the original file HANDLE for
the operation's completion query. Event-close failure is quarantined and never
retried by numeric value. These invariants still require fake-kernel integration
against the actual transport methods and separate Windows 10/11 validation.
They do not establish native completion, alias identity, cross-interpreter
limits, or game behavior.

The same native retirement work is required in both
python/ets2ap/control_client.py and the WinPipe implementation in
python/ets2ap/ui_server.py; both paths can otherwise release event or
OVERLAPPED resources without confirmed terminal completion. Existing
ControlSession post-connect stop and late-read client-identity guards are
already present. The remaining neutral-heartbeat post-wait stop window,
shared-provider ownership, and in-flight native operation behavior are not
fixed by those guards.

The WPF integration remains design-only. One serialized UI ingress must cover
status, both expiry timers, Copy, process exit/restart, close, and accessibility
announcements. A synchronous invalidation revision prevents stale queued work
from publishing or copying after close/epoch/token faults; a bounded-queue
overflow latches a fail-closed fault. Copy is deferred, resamples time when
processed, and uses the same committed immutable record as the visible values.
This still cannot make multiple WPF dependency-property notifications or
external UI Automation reads physically atomic. The live rules also require
version agreement, all current telemetry error-state behavior, and SpeedMps
before treating telemetry as fresh. No WPF implementation or UI Automation
acceptance has been performed.

Edited by: OpenAI-Codex_Responsible: Source_Code


## Production adapter integration boundaries

The v3 coordinator is a Control.v1-only model. Its one-generation, two-operation, 513-byte allocation cap cannot be reused as a whole-process budget because the current application also uses the separate UI.v1 named pipe. ControlClient can have one status read and one neutral write in flight at once. The current serve call graph performs one UI pipe connect, read, or send operation at a time on its main thread, while the ControlSession worker runs concurrently. The UI connect operation can overlap the control client startup.

If those current serialization boundaries are enforced, the combined overlapped budget must reserve at least three operation/event slots: one Control.v1 read, one Control.v1 write, and one UI.v1 connect/read/write operation. Control.v1 needs 513 native buffer bytes (256 read plus 257 bytes-based write). UI.v1 needs up to 65,536 bytes for a read and 65,541 bytes for a write: the maximum 65,536-byte JSON body plus four framing bytes and the extra NUL allocated by create_string_buffer(bytes). The largest simultaneous native-I/O buffer total is therefore 66,054 bytes. These figures exclude Python frame accumulators and encoded copies, parsing objects, event and record overhead, and synchronous process/security handles; they are not an RSS bound. A future concurrent UI send/read path would require a larger reserved UI budget.

ControlClient needs a generation lease before provider connect and must hold it through handle binding, peer verification, the complete neutral command packet, and all cleanup. Each send_command and read_status call needs one immutable frame lease across every partial operation and parser cleanup. A read WAIT_FAILED, API exception, or unknown completion retires the same generation before another heartbeat can submit. The broker must own close/reconnect ordering; closing a numeric handle or event while an API, consumer, or old frame is active is not safe.

WinPipe has a different lifetime: its server pipe handle persists while logical UI client connections are accepted and disconnected. A connection generation must cover ConnectNamedPipe, client verification, each entire read_frame/send frame, and DisconnectNamedPipe. The next connect must wait until the prior generation and any frame cleanup have retired; final handle close is a separate lease. UI and Control.v1 providers must supply trustworthy canonical identities to one shared module broker. Unknown or aliased wrappers remain exclusive, and separate import namespaces or interpreters are not covered by a module singleton.

This section is an integration contract, not a production adapter. It does not prove that real Windows completion results or provider handoffs satisfy the model.

Edited by: OpenAI-Codex_Responsible: Source_Code


## Two-pipe shared admission model update

The isolated candidate now includes an `ApplicationServiceBroker` model for the current Control.v1 and UI.v1 call graph. This section supersedes the earlier illustrative eight-record/4,096-byte proposal for these two services; it is still a candidate policy, not a production adapter.

- Control.v1 reserves two operation slots, two event slots, 513 tracked ctypes-buffer bytes (256-byte read plus 257-byte bytes-based write allocation), and one service pipe handle. This preserves one read and one write at once.
- UI.v1 reserves one operation slot, one event slot, 65,541 tracked bytes, and one service pipe handle. The byte reservation covers the maximum 65,536-byte read allocation or a maximum framed write allocation including the extra NUL. It relies on `serve` keeping connect/read/send operations serialized on its main thread.
- The combined service reservation is three operation slots, three event slots, 66,054 tracked bytes, and two service pipe handles. These counts exclude event/record overhead, parser and frame copies, synchronous process/security handles, and all other process memory; they are not an RSS limit.

The model reserves a fixed slice for each service. A quarantined Control.v1 lease therefore keeps Control.v1 unavailable but does not take the separately reserved UI.v1 slice, and vice versa, provided the adapters supply trusted, distinct canonical provider identities. An unknown identity is exclusive across the shared broker; equal canonical identities cannot be leased by both services because the providers may alias. The candidate broker is an explicitly shared object, not a module/process singleton. It does not prove that every adapter, import namespace, or interpreter uses that same object. A production integration must reserve before provider I/O and release only after all native operations, consumers, events, and the service pipe handle have confirmed retirement.

For Control.v1, the model now advances neutral-handshake frame progress only for terminal `SUCCESS` evidence. A terminal cancellation (`ERROR_OPERATION_ABORTED`, 995) retires the generation; its reported count does not complete a neutral packet. A cancelled read can only use a discard lease and cannot be exposed to the parser. `WAIT` and `RESULT` are unavailable until the original submit call returns; an early unknown cancel followed by a late `PENDING` submit retains UNKNOWN and a post-submit cancellation obligation. These are model rules, not a statement that a canceled Win32 byte count is zero. Microsoft describes `GetOverlappedResult`'s output as the number of bytes actually transferred, but the exact named-pipe interpretation alongside 995 and the chosen immediate/pending completion handling remain for Windows 10/11 validation: https://learn.microsoft.com/en-us/windows/win32/api/ioapiset/nf-ioapiset-getoverlappedresult .

The directly invoked fake-only probe returned 15 check sections. It does not call Win32, does not connect either service adapter to this broker, and does not establish provider identity, real cancellation, handle/event retirement, WPF presentation, or game behavior.

Edited by: OpenAI-Codex_Responsible: Source_Code


## UI research V4 review follow-up

Carry this static finding into the later UI integration candidate: the V4 research text checks contradictory state/error reports for accepted sequence values, but an older sequence currently returns before the same-revision contradiction check. A previously accepted ready record can therefore survive a later-arriving, lower-sequence fault record with the same epoch, generation, revision, and otherwise comparable trusted version/time. If the policy is to fail closed on observed same-revision contradictions, compare those facts before the stale-sequence early return, scoped to the same epoch and generation; never carry a revision comparison across generation changes. The supplied V4 SHA-256 is `02E3519691760211213F7FA5A5BE0BD54625433B041296F625EBECCA97F878A`. This note is a review requirement, not a verified fix: V4 remains uncompiled and unwired.

Edited by: OpenAI-Codex_Responsible: Source_Code
