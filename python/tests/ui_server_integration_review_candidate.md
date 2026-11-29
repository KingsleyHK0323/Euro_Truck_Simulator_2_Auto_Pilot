# UI.v1 server: integration change candidate

This is a reviewable design and illustrative diff, not an applicable patch.
It does not modify or connect production code. The proposed real native backend,
persistent idle read, and common application broker are not implemented.

## Fixed review inputs

- python/ets2ap/ui_server.py: SHA-256 C1F54F3719BC51311F527A74A249C7D869C8DD2DF458F654DACEE5387CDF74EF
- python/tests/ui_server_lifecycle_research_v4.py: SHA-256 5D4558489BB2E1194787A17600B2D6B7DD1971E7A0F0A23561954AFEDB1350D6
- python/tests/ui_server_adapter_research_v3.py: SHA-256 6469D7AD95BD47031E4BBABBC2225FD6FC3D9517C969A3A72DB42943EF8E4154
- python/tests/transport_generation_candidate_v3.py: SHA-256 5D61191F1A1BADBBBA90529F0D7F9ECA02612ED967A0A93BDD12BA1A4ADFB53D

These files can change independently; recheck every hash before implementing a
diff. The adapter uses fake resources and is not a real ctypes implementation.

## Existing behavior to preserve

1. Create one local, first-instance byte-mode server pipe with the current
   same-user ACL and remote-client rejection. Verify the client image and SID
   before processing its hello. The current identity code has separate
   process-lifetime and PID-reuse questions; this candidate does not fix them.
2. Read a four-byte little-endian length followed by 1..65,536 UTF-8 JSON bytes.
   Keep ui_protocol.parse's depth, duplicate-member, finite-number, envelope,
   ID, version syntax, timestamp, and payload-object checks.
3. On each connection, accept only hello with a UI ID, major version 1, and a
   nonempty supported_versions list; choose the first locally supported common
   version, send hello_ack and config. Reject unsupported lists as today.
4. Retain per-connection seen request IDs, selected version, last state,
   revision, event counter and status timing. Reject reused/non-UI request IDs;
   preserve the current major-version check and response IDs.
5. For get_status and disengage, require the existing empty payload. For engage,
   keep the existing disengage-first and CONTROL_UNAVAILABLE/MALFORMED_MESSAGE
   behavior. Do not activate driving control or add set_config implicitly.
6. Preserve direct responses and unsolicited status construction, revision
   increments on state/error change, v1.3's 50 ms event-spacing rule, and the
   existing 50 ms (v1.3) / 250 ms (legacy) first-byte idle waits. Preserve the
   one-second frame-assembly timeout measured after the first observed bytes.
7. Preserve the current safety and status revalidation paths and the
   ControlSession lifecycle. Protocol parsing alone is not request validation.

The protocol document currently describes set_config, engage evaluation, and
process-scoped revision more broadly than the existing serve implementation.
This integration must not present those described features as implemented or
silently change the existing connection-scoped behavior.

## Illustrative serve diff

The names below specify a required future transport interface; they do not exist
in the current production module. Ellipses stand for the unchanged business
logic, so this is deliberately not an applyable patch.

~~~diff
- pipe = WinPipe(trusted_ui_image)
+ pipe = NativeUiServerPipe(trusted_ui_image, app_broker, shared_stop_gate)

  while True:
-     pipe.connect()
+     session = pipe.accept_verified_session()
+     if session is None:
+         break
      try:
-         if not pipe.verify_client():
-             continue
-         hello = pipe.read_frame(1000)
+         hello = pipe.read_frame(session, idle_ms=1000)
          # Keep the existing hello and selected-version checks verbatim.
          ...
-         pipe.send(message(...))
+         pipe.send(session, message(...))
          ...
-         request = pipe.read_frame(50 if selected_version == "1.3" else 250)
+         request = pipe.read_frame(
+             session, idle_ms=50 if selected_version == "1.3" else 250)
          # Keep request ID, version, type, payload, and safety checks verbatim.
          ...
      finally:
-         pipe.kernel.DisconnectNamedPipe(pipe.handle)
+         result = pipe.retire_and_disconnect(session)
+         if result is not DRAINED:
+             raise UiPipeQuarantined("session did not drain")

  finally:
      if control_session is not None:
          control_session.close()
-     pipe.close()
+     result = pipe.stop_and_close()
+     if result is not DRAINED:
+         raise UiPipeQuarantined("server did not drain")
~~~

The real replacement must preserve exception propagation and cleanup even when
ControlSession.close raises. It must never treat PENDING, UNKNOWN, a timeout,
or a successful cancellation request as DRAINED. The fake adapter's current
API is a research step interface, not the NativeUiServerPipe above.

## Candidate idle-preserving mechanism

A possible design avoids cancelling a read on an ordinary idle interval:

1. Start one first-prefix ReadFile using a unique event and OVERLAPPED, capture
   the server handle and session, and keep the operation and frame lease alive.
2. On each service iteration wait at most the selected idle interval. On a
   normal timeout, return None without submitting another read or releasing
   the buffer, event, OVERLAPPED, handle, or frame. Continue polling the same
   operation on the next iteration.
3. Send unsolicited status using a distinct write event/OVERLAPPED while that
   read is pending. On a signaled read, query completion against its captured
   handle and operation. Consume only verified successful bytes. Begin the
   assembly deadline when the first bytes are observed, as in the current code.
4. If a partial prefix/payload stalls, the peer disconnects, shutdown starts,
   the wait fails, or a result is ambiguous, retire the session, request
   cancellation where applicable, and retain resources until terminal evidence
   and all outstanding API/callback references have retired. Otherwise
   quarantine; do not reconnect on the same handle.
5. The current research lifecycle permits only eight wait/query attempts per
   operation. It would quarantine a healthy long-idle connection. A separate
   reviewed change must bound work per event-loop iteration without treating
   ordinary repeated idle waits as lifetime failures. Avoid a busy loop.

This mechanism is a proposal. It has not been implemented or tested, and
Windows timing, simultaneous read/write, cancellation, and byte counts remain
unverified. It avoids relying on an unproven zero-byte result after cancellation;
it does not establish a hard wall-clock deadline.

## Shared budget choice

The current ApplicationServiceBroker research snapshot reserves UI one
operation/event and 65,541 represented buffer bytes; the combined Control+UI
budget is three operations/events and 66,054 bytes. That only covers serialized
UI I/O. A retained UI read concurrently with a maximum UI write needs:

- UI: two operations and events, up to 65,536 bytes for the body read plus
  65,541 bytes for the framed bytes-based write, totaling 131,077 bytes.
- Control+UI: four operations and events and at least 131,590 represented
  buffer bytes, plus two pipe-handle slots.
- The standalone UI lifecycle declares a conservative 131,081-byte maximum
  from two generic direction maxima. If the application broker reserves that
  declared ceiling rather than proven frame-specific maxima, its combined
  ceiling must be at least 131,594 bytes instead.

These are allocation-credit calculations, not measured memory or RSS. Python
frame copies, decoded objects, process/security handles, and overhead are extra.
A serialized one-UI-slot design remains possible, but cannot use the proposed
persistent read while sending status without another safe handoff design.

## Mandatory evidence before an implementation can be proposed

- An immutable real-operation record, event creation/close ownership, captured
  server/session identity, same-handle query, partial read/write accounting,
  and bounded native/consumer/dispatch references; unknown cases retain leases.
- One production broker and stop gate with proven ownership across all relevant
  import paths and interpreters, plus an explicit interpreter-shutdown policy.
  A module-global Python reference alone does not provide that proof.
- Fake-kernel regressions for idle/pending status writes, stop versus submission,
  late event/handle acquisition, cancel versus completion, callback lifetime,
  malformed and duplicate requests, protocol-version fallback, and budget
  exhaustion. Synthetic checks are not Windows evidence.
- Separately authorized Windows 10/11 validation of immediate and pending
  connect/read/write, ERROR_PIPE_CONNECTED, cancellation/completion races,
  repeated idle intervals, disconnect/reconnect, handle reuse, peer verification,
  and app shutdown; then desktop and game acceptance when authorized.
- A reviewed resolution for the request/version/spec differences and for any
  remaining Control.v1 lifecycle risks. No runner, workflow, build, or real
  Windows API is invoked by this document.

## Platform references

- [ConnectNamedPipe](https://learn.microsoft.com/en-us/windows/win32/api/namedpipeapi/nf-namedpipeapi-connectnamedpipe)
- [DisconnectNamedPipe](https://learn.microsoft.com/en-us/windows/win32/api/namedpipeapi/nf-namedpipeapi-disconnectnamedpipe)
- [CancelIoEx](https://learn.microsoft.com/en-us/windows/win32/api/ioapiset/nf-ioapiset-cancelioex)
- [GetOverlappedResult](https://learn.microsoft.com/en-us/windows/win32/api/ioapiset/nf-ioapiset-getoverlappedresult)

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->
<!-- Edited by: OpenAI-Codex_csp_review -->
