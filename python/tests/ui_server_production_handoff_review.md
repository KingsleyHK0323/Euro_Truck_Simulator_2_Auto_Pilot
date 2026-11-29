# UI.v1 server: production handoff review

This is an illustrative change design, not an applicable patch. The research
adapter uses a synthetic kernel and private Python broker fields. It is not a
ctypes backend and is not connected to `serve`. In particular, the V5 fake
checks do not prove Windows I/O, lifetime, peer identity, or shutdown behavior.
The earlier `ui_server_integration_review_candidate.md` remains relevant for
protocol preservation, a possible persistent idle read, and shared allocation.

## Fixed review inputs

- `python/ets2ap/ui_server.py`: SHA-256 `C1F54F3719BC51311F527A74A249C7D869C8DD2DF458F654DACEE5387CDF74EF`
- `python/tests/ui_server_lifecycle_research_v4.py`: SHA-256 `5D4558489BB2E1194787A17600B2D6B7DD1971E7A0F0A23561954AFEDB1350D6`
- `python/tests/ui_server_adapter_research_v5.py`: SHA-256 `3E20FCC5B7D6BA0B6D11D42D7141C9F896EE96BAA501573DA7E2A865F7829432`
- `python/tests/ui_server_adapter_research_v5_probe.py`: SHA-256 `35EA26AE67CA0DF26E73AE25F980E62F51E8C1A7778CE365705EA9B70FDA15AF`
- `python/tests/transport_generation_candidate_v3.py`: SHA-256 `5D61191F1A1BADBBBA90529F0D7F9ECA02612ED967A0A93BDD12BA1A4ADFB53D`

Recheck all hashes before preparing a real change. Separate, unreviewed working
tree changes must be preserved.

## Required changes at the existing methods

1. `WinPipe.__init__` (lines 69–90): acquire a shared application-level server
   and handle reservation before `CreateNamedPipeW`. Hand off the exact returned
   handle and captured error into that reservation even if stop races acquisition.
   A failed or interrupted handoff with an unknown acquired handle must keep the
   reservation quarantined. Preserve the current ACL, first-instance flag, byte
   mode, remote-client rejection, and descriptor cleanup. The current identity
   code also owns process/token handles and needs its own reviewed cleanup rules.
2. `connect` and `_finish` (lines 163–177 and 198–213): attach a generation to
   the exact server handle and capture each event, `OVERLAPPED`, count cell and
   API call under a bounded reservation. Distinguish immediate completion,
   `ERROR_PIPE_CONNECTED`, pending, cancellation requested, terminal success,
   terminal cancellation, and unknown results. Wait, query and cancel must use
   the captured handle and operation, not a mutable `self.handle`.
3. `_io` (lines 215–233): keep the buffer, event, `OVERLAPPED` and any API output
   cells rooted until terminal completion, consumer copy and every admitted API
   call have returned. The event-close, broker operation release and read/write
   local metadata commit must be one guarded handoff. Failed or uncertain
   handoff must prevent new work and quarantine the actual broker, not merely
   change an adapter-facing status string. Do not close an event just because a
   wait timed out or `CancelIoEx` returned success.
4. `read_frame` (lines 235–264): retain one pending first-prefix read across
   normal idle intervals, and keep the current four-byte prefix, `MAX_FRAME`,
   parse checks and one-second assembly deadline. A timed-out idle wait is not
   evidence that zero bytes were consumed. Partial reads must commit in order;
   a discarded successful read that advanced the stream must retire the session.
5. `send` (lines 266–273): bind each framed response to immutable bytes, the
   exact session and frame, and a private offset. Do not admit another chunk
   until event cleanup and offset commit finish together. A successful partial
   write cannot be discarded and resent from the old offset.
6. `close` and `serve` (lines 275–276 and 579–711): replace direct handle close
   and direct `DisconnectNamedPipe` with captured per-session retirement and
   close evidence. Unknown or pending completion cannot be treated as drained;
   preserve the old session's ownership until all calls and dispatches retire.
   Cleanup must run even when `ControlSession.close()` raises, and must not
   reuse a session or handle while an old callback or operation still owns it.

The following illustrates the intended call boundaries, using names that do not
yet exist. It is deliberately incomplete and must not be applied as source code:

```diff
 class WinPipe:
-    def _io(self, data: bytes | int, *, write: bool, timeout_ms: int) -> bytes | int:
-        event = self.kernel.CreateEventW(None, True, False, None)
-        ...
-        finally:
-            self.kernel.CloseHandle(event)
+    def _io(self, session, frame, data, *, write, timeout_ms):
+        ticket = self.backend.reserve_and_submit(session, frame, data, write=write)
+        completion = self.backend.observe_same_operation(ticket, timeout_ms)
+        return self.backend.commit_or_quarantine(ticket, completion)

     def read_frame(self, idle_ms: int = 500) -> dict | None:
-        first = self._io(4, write=False, timeout_ms=idle_ms)
+        first = self.receiver.observe_retained_prefix(idle_ms)
+        # A normal pending result keeps the same session, buffer, event and read.
         ...

-                pipe.kernel.DisconnectNamedPipe(pipe.handle)
+                pipe.retire_and_disconnect(session)  # only after verified drain
```

`reserve_and_submit`, `observe_same_operation`, `commit_or_quarantine`, and
`observe_retained_prefix` do not exist. The real implementation must define
their result types, exception behavior, exact ownership and native evidence
before any source lines can safely be replaced. The snippet does not define a
complete API or prove that a Python exception handler will always run.

## Handoff, reentrancy and resource blockers

- V5's validated synthetic handoff covers selected read-consumer, discard,
  connect, and write exceptions before and after fake event close. It cannot
  prove safety if interruption occurs before the guard is installed, repeatedly
  within cleanup, during process termination or during interpreter shutdown.
  A production design needs an actual broker-owned transaction/quarantine API;
  direct assignment to `_broker._state` is only a model technique.
- The V5 barrier rejects another operation's query while a handoff is active;
  stop and cancellation remain possible. Already admitted work can have late
  effects. Whether and how the real backend can cancel, wait and reap all such
  operations still needs a complete API and native verification.
- `serve` currently handles a request and writes its response synchronously.
  The fake permits one same-thread response during its publication callback
  only while no other admission is present. A concurrent admission can still
  reject the response handoff after a write has already been submitted. That is
  not a complete compatibility solution. One option for review is to create a
  bounded immutable response intent while holding the session/publication lease,
  then dispatch it through a serialized writer before releasing the necessary
  session ownership. Another is an explicitly reserved synchronous response
  admission. Neither has been implemented or shown equivalent to current timing.
- The lifecycle research permits eight wait/query attempts per operation. It
  cannot keep an otherwise healthy prefix read pending indefinitely across 50 ms
  or 250 ms idle intervals. A bounded per-iteration, non-busy-loop policy is
  needed without treating normal idle as terminal.
- The current application broker's UI credit is one operation/event and 65,541
  represented buffer bytes. A retained 65,536-byte UI read plus a 65,541-byte
  UI write needs two UI operation/event slots and 131,077 represented bytes;
  with the current Control allocation, at least four total operation/event slots
  and 131,590 represented bytes, plus separate handle slots. If reserving the
  UI model's generic 131,081-byte ceiling, the combined total is 131,594. These
  figures are credits, not RSS bounds, and exclude decoded objects and overhead.
- One shared owner and stop gate must cover the actual Control and UI resources.
  Python module globals, custom fake owners and `threading.local` callback flags
  alone do not establish cross-import, cross-interpreter, shutdown or process-
  wide ownership. Unknown results must consume bounded credits until a reviewed
  retirement policy establishes that release is safe.
- UI.v1 parsing and publication leases do not replace the existing hello, ID
  uniqueness, version selection, request type/payload, revision and disabled
  engagement logic. Native peer PID/image/SID verification and PID reuse remain
  separate security concerns.

Before production integration, obtain an independent review of the fixed
candidate, prepare a complete reviewable source patch and appropriate bounded
fake checks, then separately authorize real Windows 10/11 I/O, desktop and game
validation. No local runner, workflow, build, installation or true Win32 call
was used to produce this document.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->
<!-- Edited by: OpenAI-Codex_csp_review -->

## Return delivery and response identity blockers

A successful internal metadata commit is not proof that the calling code received
its return value. V5 marks the handoff committed before returning, so a synthetic
asynchronous exception at that boundary can leave the caller uncertain without
quarantining the broker. A retry can duplicate an already-sent response or attempt
to reuse a completed ticket. A future interface needs a bounded, stable operation
identity and an explicit caller-receipt or recovery-query contract; where outcome
cannot be established, preserve the session and deny reuse. Neither a receipt nor
a local completion alone proves that the peer processed the response exactly once.
This is a research-adapter finding, not a demonstrated production exploit.

The V5 same-thread callback exception checks adapter admission and thread-local
callback context, but it does not bind a write job to a specific publication,
validated request ID, and response ID. Before integration, the trusted protocol
layer must bind an immutable response intent to the precise session, publication,
and validated request, and prevent cross-request substitution before submission.
Add bounded checks for multiple requests, foreign or stale publication identities,
and interrupted response delivery. The current fake probe covers only one request
and does not establish this binding or concurrent `serve` compatibility.
