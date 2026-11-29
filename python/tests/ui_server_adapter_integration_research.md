# UI.v1 server adapter: review map

This is an integration review artifact, not an executable patch. No production
file has been replaced or connected to the research adapter.

Reviewed source snapshot: python/ets2ap/ui_server.py, SHA-256
C1F54F3719BC51311F527A74A249C7D869C8DD2DF458F654DACEE5387CDF74EF.
Research adapter: ui_server_adapter_research.py, SHA-256
CAB6483D74A8786FC3758E669E1AF16A8BC830F25ECC980DB1E07422BE5D968E.
Research lifecycle model: ui_server_lifecycle_research_v4.py, SHA-256
5D4558489BB2E1194787A17600B2D6B7DD1971E7A0F0A23561954AFEDB1350D6.

## Proposed integration boundaries

| Existing source boundary | Research operation | Remaining work before production |
| --- | --- | --- |
| WinPipe.__init__, connect | open_server, begin_connect, query, finish_connect | A real native backend must capture the server handle, event, OVERLAPPED, count cells, and terminal status without losing a late result on interruption. Preserve existing access control and client verification. |
| WinPipe._finish, _io | _issue, query, cancel, _close_event | Bind every real API call and completion to the captured handle and OVERLAPPED; retain all backing memory until terminal completion and all callers return. Unknown outcomes remain quarantined. |
| WinPipe.read_frame | begin_read, issue_read, consume_read, prepare_publication, deliver, end_read | Keep one session/frame lease across prefix and payload, decode the real length, and retain existing ui_protocol.parse validation. Integrate publication at the actual consumer boundary. |
| WinPipe.send | begin_write, issue_write, finish_write_chunk, end_write | Preserve the actual encoded bytes and account for short writes; confirm the native buffer remains alive until completion. |
| serve session finally | disconnect | Disconnect only after all session calls, dispatch leases, native operations, and event closes have retired. Unknown disconnect does not authorize reuse. |
| WinPipe.close and service stop | request_stop, close_stopped | Integrate a shared admission/stop owner and explicit shutdown coordination; a pending result is not proof that native calls have stopped. |

The adapter's fake kernel interface supplies create_server, create_event,
submit, query, cancel, and capture. Result objects carry the synthetic call
identity, server handle, event cookie, and OVERLAPPED identity. An owned
captured call sent to a different finish handler is quarantined; a foreign or
already-consumed token is rejected without changing the current adapter.

## Material limitations

- Current read_frame treats a timeout before any first byte as idle. The
  research lifecycle conservatively retires the session after a cancelled read.
  It is therefore not behavior-compatible with the current service.
- A possible idle-reuse contract would require the same server handle and
  session, terminal completion, independently established zero consumed bytes,
  no bytes previously consumed in the frame, and retirement of every native
  call, buffer consumer, and event reference. A fake zero count does not prove
  those conditions for a cancelled Windows named-pipe read.
- A stop request that returns pending may precede a previously admitted
  CreateNamedPipe call actually entering the OS. The late result must remain
  captured and be closed or quarantined before shutdown can be called complete.
- A publication callback admitted before retirement may begin its external
  effect after retirement returns. Its lease only prevents session reuse until
  the callback wrapper exits; it cannot retract the effect.
- The default owner and stop gate are single module-instance research objects.
  Custom owners/gates are for isolated checks. Neither multiple interpreters or
  import aliases nor interpreter finalization are protected by this model.
- AcquisitionInterrupted is a fake handoff aid. It does not prove that a real
  Python/ctypes call can retain a handle if interruption occurs between native
  return and assignment. No independent Win32 result is established here.
- The model bounds individual frame/operation sizes and represented native
  buffers. Python frame copies, decoded JSON, allocator overhead, process RSS,
  operating-system resources, and elapsed time are not hard-bounded by that
  accounting.
- Existing SID/image checks and PID lifetime/reuse require their own review.
  No identity or authentication guarantee follows from the fake kernel.
- Direct fake-kernel checks do not establish real Windows 10/11, desktop UI,
  game, deployment, or hardware behavior.

## Platform references

- [ConnectNamedPipe](https://learn.microsoft.com/en-us/windows/win32/api/namedpipeapi/nf-namedpipeapi-connectnamedpipe)
- [DisconnectNamedPipe](https://learn.microsoft.com/en-us/windows/win32/api/namedpipeapi/nf-namedpipeapi-disconnectnamedpipe)
- [CancelIoEx](https://learn.microsoft.com/en-us/windows/win32/api/ioapiset/nf-ioapiset-cancelioex)
- [GetOverlappedResult](https://learn.microsoft.com/en-us/windows/win32/api/ioapiset/nf-ioapiset-getoverlappedresult)

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->
<!-- Edited by: OpenAI-Codex_csp_review -->
