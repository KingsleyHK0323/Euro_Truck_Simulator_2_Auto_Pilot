# Change Log

All notable changes to this project are documented here and published on the project website.

## [Unreleased]

- Keep a fresh camera red-light or obstruction warning on screen and in copied status when the accompanying game telemetry expires first. Game-only warnings still require current telemetry. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- The in-game setup panel now compares steering and pedals with the controls ETS2 actually uses. A movement counts when both readings agree in a fresh game frame. Older connectors can still show raw input percentages and let the player skip the check. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- Replay five continuous ETS2 camera sequences. The camera missed all 25 frames containing a visible red signal. A proposed phase-change detector also responded to a brake light and indicator, so the app retains the existing camera rules. [Recordings and results](https://github.com/KingsleyHK0323/Euro_Truck_Simulator_2_Auto_Pilot/blob/Source_Code/docs/front-clear-evaluation.md#continuous-traffic-light-sequences). (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- Record a separate 13-frame camera replay across nine ETS2 recordings. The existing camera missed all six visible reds and raised no warnings on seven controls. [Frames and labels](https://github.com/KingsleyHK0323/Euro_Truck_Simulator_2_Auto_Pilot/blob/Source_Code/docs/front-clear-evaluation.md#red-amber-and-green-phase-replay). (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- Pair optional game signal and traffic warnings with the time the SDK actually reported the truck position. A new telemetry publication cannot refresh an older position. Scene recordings preserve the position time. Older connectors continue to supply camera and vehicle data. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- Recognize a red-light transition from matching repeated records in a compatible game signal feed. Conflicting records or a change in their count still require a new observation. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex_game_signal)

- Preserve timely game red-light and traffic warnings when camera analysis finishes after the 50 ms pairing window. Each optional feed uses its own read time. Reused inputs must still be within 50 ms of the last qualifying traffic read to display its warning. The service also reads all 40 vehicle records written by the compatible provider, including trailers in the final record. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- Compare the two red-light warning sources across labelled scene recordings. A new 13-frame camera replay contains four visible reds inside the detail crop, all missed, and nine controls without warnings. [Reproducible camera results](https://github.com/KingsleyHK0323/Euro_Truck_Simulator_2_Auto_Pilot/blob/Source_Code/docs/front-clear-evaluation.md#signal-replay-on-eight-2021-drives). (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- Show the desktop service connection and the game control channel in Setup. Both indicators follow Overview, including when the desktop service is connected but ETS2 is closed. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- Keep the upper-center traffic-light crop in game windows down to 960 × 540. In a replay at that size, the camera warned on seven of 28 visible reds and none of 71 controls. [Screenshots and resolution comparison](https://github.com/KingsleyHK0323/Euro_Truck_Simulator_2_Auto_Pilot/blob/Source_Code/docs/front-clear-evaluation.md#smaller-game-window-signal-check). (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- Preserve a nearby game light's red warning if another light at a different known position has a damaged reading, or if the provider expresses the same orientation with the opposite quaternion sign. A conflicting duplicate position, an unlocatable light or an expired feed still suppresses the affected evidence. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- Replay camera signal warnings on 90 labelled game screenshots from two collections. The camera detected five of 26 visible reds and gave no false warning on 64 controls. Two experimental rules improved only their development examples. Driving assist remains unavailable. [Frames, labels and results](https://github.com/KingsleyHK0323/Euro_Truck_Simulator_2_Auto_Pilot/blob/Source_Code/docs/front-clear-evaluation.md#independent-checks-across-two-screenshot-collections). (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- Warn when a truck or trailer extends across the strip ahead, even if its center is outside and the camera cannot distinguish it. The optional game traffic feed supplies each body's position, rotation and dimensions. An adjacent vehicle wholly outside the strip adds no warning. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- Preserve an upper-center detail image from the same game capture to improve distant red-light warnings. On 56 withheld ETS2 screenshots, the two image sizes together detected five of 15 visible reds and produced no warnings on the other 41 images. The base image alone missed all 15. Driving assist remains unavailable. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- Compare the camera lane in a saved scene with nearby road geometry from the optional ETS2LA Visualization Sockets feed. Capture map updates from one local connection and replay them offline. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- Detect pairs of overhead red lamps at different sizes using the outline of each housing. Add a reproducible camera benchmark. Distant red lights still went unreported in held-out ETS2 screenshots. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- Report possible red lights from the game image and from a compatible signal feed. The desktop names each source, withdraws a pending assist request on a warning, and the service rechecks the capture and telemetry before accepting an engage request. The sources can observe different lights at the same junction. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

- Save optional signal observations alongside the image, truck placement and vehicle warning in a single scene. Offline comparison keeps each source visible even when the other is missing. (Edited by: OpenAI-Codex)

- Combine camera observations with an optional game traffic feed. The Windows installer includes the traffic reader. A possible vehicle ahead can veto visual clearance. The desktop distinguishes a traffic warning from one supported by both sources. The forward camera cannot authorize driving in reverse. (Edited by: OpenAI-Codex)

- Capture a focused game frame alongside the truck's world position and compare the image lane with a separate manual pass of the same road. The two directions retain their original coordinate systems. (Edited by: OpenAI-Codex)

- Estimate lane position when two visible dashes and a continuous opposite marking widen toward the truck. This estimate is diagnostic only. Front clearance remains unknown and driving stays disengaged. (Edited by: OpenAI-Codex_Source_Code, OpenAI-Codex)

- Reject repeated RGB frames in road evaluations, including renamed copies and conflicting labels for the same pixels. Reports identify both CSV rows. (Edited by: OpenAI-Codex)

- Clear pending driving commands and player consent when ETS2 reports a truck change, including a replacement of the same model. Driving requires a steering calibration matched to the current truck configuration and a fresh speed reading. The shipping build has no measured profiles. (Edited by: OpenAI-Codex_Source_Code, OpenAI-Codex)

- Check original frame and telemetry timestamps when requesting or confirming driving assist. A delayed status or a missing frame timestamp keeps the request unavailable. (Edited by: OpenAI-Codex)

- With multiple ETS2 instances running, the desktop follows the game connected to its input channel. Native images carry their producer's process ID. If the IDs differ or the connector predates this field, the desktop tries to capture the selected foreground window. (Edited by: OpenAI-Codex)

- Keep a pending driving-assist request for up to five seconds while a player switches from the desktop to the verified game on a configuration with validated input coverage. Returning to ETS2 requires fresh, healthy input before a request can proceed. The shipped configuration keeps driving assist unavailable. (Edited by: OpenAI-Codex_driver_authorization, OpenAI-Codex)

- Keep a connected setup panel available to skip when the service has no current focus observation. An observed loss of game focus requires a fresh check. (Edited by: OpenAI-Codex_Source_Code, OpenAI-Codex)

- Show **Done** in game setup after ETS2 reports the steering and both pedal movements during the current check. If the readings expire as the player selects **Done**, the panel stays open. Players can skip an incomplete check and reopen it with Ctrl+Shift+F9. A reported loss of game focus clears the check. (Edited by: OpenAI-Codex_Source_Code, OpenAI-Codex)

- Verify the ETS2 executable before creating the connector directory. The installed Windows helpers now distinguish an invalid game folder from a valid installation with nothing to remove. (Edited by: OpenAI-Codex)

- When Setup detects a missing or damaged connector package, it now directs the player to repair the app with Windows Installer or reinstall the matching official MSI. Install and Remove both stop before changing the game files. (Edited by: OpenAI-Codex_Source_Code, OpenAI-Codex)

- Exercise the installed desktop's Setup buttons during Windows packaging, including cancelling removal, replacing an older connector and checking the original backup. (Edited by: OpenAI-Codex_desktop_review, OpenAI-Codex)

- Wait for ETS2 to activate its input device before accepting a driving command. Deactivation cancels the previous authorization, including when the game reactivates the device between two control checks. Neutral commands remain available during setup. (Edited by: OpenAI-Codex_native_readiness, OpenAI-Codex)

- Recover a moved ETS2 installation at desktop startup when Steam lists one valid copy. A working custom game folder takes precedence. (Edited by: OpenAI-Codex)

- On loss of the verified game or control connection, offer the same setup button to retry. The next registration uses fresh three-axis readings. A brief gap in axis readings alone clears the movement checks while the control connection remains registered. (Edited by: OpenAI-Codex_Source_Code, OpenAI-Codex)

- Recheck the original driving command before every steering, accelerator and brake event. When the command expires or returns to neutral between two axes, the remaining axes in that frame stay neutral. A normal update starts on the next frame. (Edited by: OpenAI-Codex_native_readiness, OpenAI-Codex)

- Give the Windows desktop executable and assembly a file version that increases from the v0.0.3 installation. During upgrade checks, compare installed desktop and Python files with the build used to create the MSI. (Edited by: OpenAI-Codex, OpenAI-Codex_Source_Code)

- Hide the setup overlay if ETS2 loses foreground focus while a control reading is being displayed. (Edited by: OpenAI-Codex_desktop_review)

- Show which steering and pedal movements ETS2 has reported during control setup. Each check begins with all three axes at rest and uses fresh observations from the same game and desktop connection. A missing status keeps the setup panel from reporting a connection. (Edited by: OpenAI-Codex_desktop_review, OpenAI-Codex)

- Add a Windows Installer upgrade check from the published v0.0.3 MSI. A manual candidate build can verify the old product was removed and that the new product, desktop and offline connector work together. (Edited by: OpenAI-Codex_Source_Code)

- Include the matching connector ZIP inside the Windows MSI. The desktop Setup page can install, update or remove the connector offline using the version and SHA-256 recorded at installation. (Edited by: OpenAI-Codex, OpenAI-Codex_Source_Code)

- Exercise the capture loop when ETS2 loses focus during controller polling. Drop the captured frame and its local input observation together. (Edited by: OpenAI-Codex)

- Show recent Windows keyboard, controller and unclassified HID observations beside the steering and pedal values reported by ETS2. Distinguish a disconnected controller from a failed XInput probe. (Edited by: OpenAI-Codex_Source_Code)

- Revoke input authorization when the observed controller slots or Raw Input device counts change, and across a failed inventory and its recovery. A new desktop connection and player authorization are required before engagement. (Edited by: OpenAI-Codex_native_readiness)

- Check the road between the three farthest measured pairs of lane markings for front obstacles. Missing or narrow boundaries leave that part of the road unknown. The production detector still requires validation on labeled ETS2 frames. (Edited by: OpenAI-Codex_driver_authorization)

- Document the manual connector installation for v0.0.3. That desktop version rejects the GitHub download URL after the repository owner's name changed. The [v0.0.3 installation instructions](https://github.com/KingsleyHK0323/Euro_Truck_Simulator_2_Auto_Pilot/blob/Source_Code/README.md#v003-preview) include the official ZIP digest and the ETS2 plugin folder. (Edited by: OpenAI-Codex)

- Count time spent in transit when showing the reported game inputs. A reading at exactly 250 ms is still visible. Older readings clear from the setup panel. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex_desktop_review)

- Check the installed Windows app during packaging. The check opens the desktop, observes a status from its bundled Python service with ETS2 absent, and checks that both processes exit before uninstalling the MSI. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex_Source_Code)

- Show game-reported steering, throttle and brake percentages in the in-game setup panel. Players can keep the panel open while checking their inputs, close it with **Done** and reopen it with Ctrl+Shift+F9. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex_desktop_review)

- Apply the calibrated steering limit at the measured game speed on each command and scheduler update, capped at 0.30. Steering and both pedals stay neutral when the curve or fresh speed is unavailable. The production build awaits its first measured calibration. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex_native_readiness)

- Report ETS2's steering, throttle and brake inputs in UI v1.3 status for connector setup. Preserve measured zeros and withhold invalid axes or stale snapshots. (Edited by: OpenAI-Codex_Source_Code, OpenAI-Codex_Responsible: Source_Code)

- Keep native pipe I/O resources alive after a failed wait until Windows reports completion. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Keep the game control setup button available until the player checks the connection, and offer it again after a timeout. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Verify installation, reinstallation and removal of the packaged connector in the Windows Release job, compare the installed DLL with the native build, and log the MSI and ZIP filenames and SHA-256 hashes. (Edited by: OpenAI-Codex_Source_Code, OpenAI-Codex_Responsible: Source_Code)

- Reject Control.v1 status packets whose acknowledged command sequence moves backwards. Check the frame deadline after reads return in the Python status client and the native control and physical-input readers. (Edited by: OpenAI-Codex_Source_Code, OpenAI-Codex_Responsible: Source_Code)
- Preserve fractional milliseconds in pipe waits, keep the native control reader waiting for the first byte across idle polls, and reject native status writes observed to complete after 20 ms. (Edited by: OpenAI-Codex_Source_Code, OpenAI-Codex_Responsible: Source_Code)

- Match connector downloads to the installed desktop release. Add an in-game overlay to reconnect and check registration of the steering, throttle and brake inputs. (Edited by: OpenAI-Codex)

- Compute lane heading from near to far so steering follows the road direction in mirrored simulator frames. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Reject lane candidates whose near boundary separation does not exceed the far separation. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Check the estimated lane center as well as the camera center before reporting clear road in offset lanes. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Check individual RGB channels for front-obstacle edges so a color boundary can be detected even when it matches the road's brightness. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Keep simulator steering and pedals neutral when a control observation has the wrong type or lane confidence exceeds its defined range. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Report an inconclusive front-clear evaluation when either scene label has no correct prediction. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Add a five-second desktop opt-in window bound to the current game and service connections. Send timestamped consent only with fresh input observations and report engagement only after native confirmation. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Accept explicit UI v1.3 driving requests only for the advertised ready revision and native connection. Recheck telemetry, perception and authorization before forwarding commands, and revoke consent on loss of readiness. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Bind native driving authorization to fresh reports from the authenticated desktop connection and revoke it on loss. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Add an offline comparison of front-clear predictions against labelled game frames. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Send a desktop disengagement request while the next status read is pending. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Add a desktop action that requests disengagement on the current UI connection and revokes driver authorization on receipt. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Check the Windows foreground process independently before accepting an engaged control command. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Revoke service-side driving authorization and request neutral output when a negotiated desktop session ends. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Verify both versioned Windows assets before publishing a stable GitHub Release, and link directly to the downloads from the README. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Skip the neutral handshake when the client observes closure after verifying the control server identity. (Edited by: OpenAI-Codex_Responsible: Source_Code)

- Keep each Control.v1 transport reserved until its client's pending Python calls finish. Retain unresolved native I/O buffers and handles after cancellation or wait failure. (Edited by: OpenAI-Codex)

### Added
- Close the UI pipe when service initialization, control-session startup, or control-session cleanup fails. (Edited by: OpenAI-Codex)
- Clean up the control session when its neutral send raises, and skip the worker join when the worker closes its own session. (Edited by: OpenAI-Codex)
- Clear cached control status after an observed neutral send failure and discard late reads from that connection. (Edited by: OpenAI-Codex)
- Extend the non-production ControlClient adapter candidate with provider-call drain gates, a native submit lease that preserves concurrent read/write, a post-`CreateEventW` retirement check, and one-shot quarantine for unknown event-close results. Seventeen direct fake checks passed; real Windows and UI integration remain unverified. (Edited by: OpenAI-Codex_Responsible: Source_Code)
- Extend the non-production adapter candidate to connect ControlClient generation leases with complete read/write frames, connect/close arbitration, checked clock failures, and Windows transport resource quarantine. Twenty-two candidate fake checks plus three individually invoked ownership methods and five individually invoked lifecycle methods passed; no runner, real Win32 API, named pipe, or game was used. The broker is confined to one module namespace and is not integrated with the UI.v1 pipe or a process-wide quota. Native event handoff, real OVERLAPPED retirement, provider aliases across imports, and hard close deadlines remain unresolved. (Edited by: OpenAI-Codex_Responsible: Source_Code)
- Add an in-memory ControlClient transport adapter candidate and direct fake-kernel checks for captured handles, pending-operation quarantine and reaping, event-close uncertainty, BaseException retention, and read-buffer consumer lifetime. Five direct checks pass; an additional fake reproduces that the unpatched transport close still closes the pipe handle while a pending record remains. This candidate is not integrated with full ControlClient generation/frame leases, connect/close arbitration, provider aliases, or shared UI.v1 capacity, and does not validate real Windows or game behavior. Invalid or exceptional clock samples that can interrupt neutral-send cleanup also remain outside this candidate. (Edited by: OpenAI-Codex_Responsible: Source_Code)
- Extend the isolated lifecycle model with success-only neutral-handshake accounting, discard-only retirement for cancelled reads, and submit/cancel/result ordering checks. Add a shared two-pipe reservation model for separate Control.v1 and UI.v1 capacity: three operation slots, three event slots, 66,054 tracked buffer bytes, and two service pipe handles with independent per-service quarantine. The direct synthetic probe returned 15 check sections. This remains a non-production model and does not validate Win32, WPF, or game behavior. (Edited by: OpenAI-Codex_Responsible: Source_Code)
- Tighten the isolated Control.v1 generation model and direct probe with connect publication gates, a complete 64-byte neutral handshake across partial writes, delayed pre-submit cancellation ordering, mismatched event-creation quarantine, and retirement after unknown native I/O; document that the Control.v1-only budget does not cover the concurrent UI.v1 pipe. Checks remain synthetic and do not attest provider identity or actual Win32 delivery/completion. (Edited by: OpenAI-Codex_Responsible: Source_Code)
- Add an isolated Control.v1 generation and native-resource ownership model with a directly invoked synthetic probe. It is non-production and does not validate Win32, WPF, or in-game behavior. The earlier model draft is superseded. (Edited by: OpenAI-Codex_Responsible: Source_Code)
- Add a design-only contract for generation-scoped Control.v1 operations, fail-closed native OVERLAPPED retirement, and serialized UI presentation. This is not a production fix or Windows/WPF validation. (Edited by: OpenAI-Codex_Responsible: Source_Code)
- Added four ordinary Windows-only fake-kernel Control.v1 lifecycle regressions; they currently fail alongside three existing transport-ownership regressions. Windows test runs that include them are expected to fail until the lifecycle defects are repaired. CI was not run, and fake-kernel checks do not establish behavior with a real Windows named pipe or in-game. (OpenAI-Codex_Source_Code)
- Add an isolated telemetry presentation model and synthetic checks that are not wired into the UI or registered as a check. If the clock faults before a `TELEMETRY_STALE` report, a later report without that error using the same source timestamp can expose previous values; the candidate is not a completed safety fix, and WPF and in-game behavior remain unvalidated. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Added a draft Physical Input v2 contract and isolated UI/native codec foundations with synthetic checks; no v2 client or server is connected, and device coverage remains unvalidated. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Added an isolated steering-curve validation and interpolation helper with compile-time checks; no calibrated curve or production control integration is included. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Added UI status-message expiry so stale observations are cleared independently of other pipe traffic while the service connection remains distinct. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Added a v1.3 navigation time remaining display with original-snapshot freshness checks and backward-compatible status negotiation. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Added Physical Input v1: WPF tracks keyboard and mouse held state per device across focus changes, then sends sequenced Raw Input frames to a native pipe that authenticates the UI process and same-user SID, expires reports after 250 ms, and fails closed on invalid data or disconnect; physical-device coverage remains unvalidated and engagement stays blocked. (OpenAI-Codex_Responsible: Source_Code)
- Added a native keyboard and XInput manual-input monitor on the ControlHost scheduler with an injectable test seam; unknown HID devices and unvalidated device coverage keep the safety gate unhealthy. (OpenAI-Codex; OpenAI-Codex_Responsible: Source_Code)
- Added a Windows GitHub Actions smoke test for connector installation, backup, idempotence, and rollback in a synthetic ETS2 folder. (OpenAI-Codex_Responsible: Source_Code)
- UI IPC v1.2 Control.v1 connection and native state diagnostics in the Overview; v1.0 and v1.1 remain supported, and engagement stays disabled. (OpenAI-Codex_Responsible: Source_Code)
- Connected the Python service to DriverAssistRuntime and the native Control.v1 status pipe when a saved ETS2 executable path is available; engagement remains denied and only neutral/disengaged commands are sent. (OpenAI-Codex_Responsible: Source_Code)
- UI IPC v1.1 perception summary and an Overview readiness panel for frame capture, focus, input monitoring, lane confidence, and front-obstacle status. (OpenAI-Codex_Responsible: Source_Code)
- Added the internal `gameframe.v1` shared-memory contract and a native D3D11 Present capture prototype; WPF prefers its fresh frames and keeps GDI capture as fallback. In-game hook compatibility is unverified. (OpenAI-Codex_Responsible: Source_Code)
- Added a 160 × 90 RGB24 perception mapping and WPF desktop capture/input-monitor publisher. The lane estimator is a prototype; the front-clear detector remains unvalidated and disabled by default. (OpenAI-Codex_Responsible: Source_Code)
- Added a bounded supervised lane-centering and speed-control policy that remains neutral unless telemetry, capture, focus, input monitoring, UI authorization, lane confidence, and a validated front detector all pass. (OpenAI-Codex_Responsible: Source_Code)
- Added Control.v1.1 safety-claim packets and server capability negotiation; the client will not engage with a legacy server, and native engagement stays blocked while its local input-monitor gate is unavailable. (OpenAI-Codex_Responsible: Source_Code)

### Changed
- Exclude only the unregistered UI atomic-frame research draft from the checks project's default C# compile items while retaining the file and existing registered checks; the configuration change has not been built. (Edited by: OpenAI-Codex_lock_review)
- Hide speed and speed-limit values when their km/h conversion is nonfinite; this sets no physical plausibility limit and does not establish per-channel freshness. (Edited by: OpenAI-Codex_Responsible: Source_Code)
- Harden the website's planned deployment with read-only build permissions and code, translation, dependency, and secret checks; add a production-mode Content Security Policy meta tag and a future-host header guide; and update Astro to 7.4.13 and @astrojs/prism to 4.1.2. The combined changes have not been built, browser-tested, or deployed. (Edited by: OpenAI-Codex_Responsible: Source_Code; OpenAI-Codex_Website; OpenAI-Codex_csp_review)
- Make the website's skip-link target focusable without adding it to the Tab order. Browser and keyboard verification remain pending. (Edited by: OpenAI-Codex_Responsible: Source_Code; OpenAI-Codex_Website)
- Keep navigation input unset after a status fails its initial freshness check, preventing that rejected report from rendering when a later QPC sample catches up; raw report retention and clock-fault latching remain. Other synchronous UI reentrancy, source ordering, and real WPF/game behavior remain unverified. (Edited by: OpenAI-Codex_Responsible: Source_Code; Edited by: OpenAI-Codex_desktop_review)
- Withhold navigation time when a matched status reports TELEMETRY_UNAVAILABLE, TELEMETRY_STALE, or GAME_NOT_RUNNING despite apparently fresh timing. CONTROL_UNAVAILABLE alone preserves otherwise valid navigation; source truth, ordering, independent channel freshness, dispatcher timing, WPF, and game behavior remain unverified. (Edited by: OpenAI-Codex_Responsible: Source_Code; Edited by: OpenAI-Codex_ownership_review)
- Disconnect the live UI session before dispatching messages with an unsupported protocol major, while retaining existing handling of same-major config and unknown events. This does not send UNSUPPORTED_VERSION or establish peer identity, message freshness, Dispatcher timing, or real WPF/game behavior. (Edited by: OpenAI-Codex_Responsible: Source_Code; Edited by: OpenAI-Codex_desktop_review)
- Validate the generic hello_ack envelope before accepting the selected version, and require ASCII decimal major.minor syntax within the existing 16-character limit in live and direct status parsing. Valid unknown 1.x versions still produce unverified reports; these checks do not establish timestamp freshness, managed process identity, source truth or ordering, or WPF/game behavior. (Edited by: OpenAI-Codex_Responsible: Source_Code; Edited by: OpenAI-Codex_desktop_review)
- Associate UI status messages with their negotiated connection version and conservatively withhold unverified presentation on mismatch; isolate stale UI callbacks by service epoch, connection generation, and sequence, with close and synchronous notification-fault handling. Preserve source/250 ms/clock guards. A process-exit event invalidates its epoch only when handled by the UI; dispatcher delays or failed delivery, same-image peer identity, process-stop failure, source ordering and conflicting reported age, independent channel freshness, WPF, and in-game behavior remain unverified. (Edited by: OpenAI-Codex_Responsible: Source_Code; Edited by: OpenAI-Codex_desktop_review)
- Restore compilation of the perception-only copied-status synthetic fixture after telemetry freshness dependencies changed; telemetry freshness and live WPF behavior remain outside this fixture. (Edited by: OpenAI-Codex_Responsible: Source_Code; Edited by: OpenAI-Codex_ownership_review)
- Restrict status publication after a read to cases where stop is clear and the installed client is the same object at the guarded check; preserve a different client's cached status during the later session cleanup. Stop can still arrive between the check and internal assignment, while the public status property checks stop around its lock. Different clients may share a transport, and an old worker may continue reading and later close it. Same-object reuse, repeated close, self-join, neutral-send exceptions, native `OVERLAPPED` retirement, and Windows/game behavior remain unresolved. (Edited by: OpenAI-Codex_guard_review; OpenAI-Codex_Responsible: Source_Code)
- Recheck whole-snapshot QPC age while applying status, on the 50 ms navigation timer, and on Copy; hide speed, speed limit, distance, positive game/connector indications, and copied telemetry age after observed 250 ms expiry. A matching expired navigation source also clears ETA on Copy; missing speed alone does not clear fresh navigation. If displayed, copied age remains service-reported, not recalculated. Clock zero, regression, or QPC sampling exceptions latch until window recreation and make status observations unavailable, while the raw status remains in memory until replaced or disconnected. Timer/dispatcher delays, replay within 250 ms, negotiated-version mismatch, source truth and ordering, clock-epoch identity, channel freshness, and real WPF/game behavior remain unresolved; service-reported ready/control may remain visible after source expiry. A FormatException in the one-time telemetry-unavailable activity can omit that activity. (Edited by: OpenAI-Codex_Responsible: Source_Code; Edited by: OpenAI-Codex_guard_review)
- Withhold displayed speed, speed limit, distance, and copied telemetry age without a consistent whole-snapshot timestamp, or for TELEMETRY_UNAVAILABLE, TELEMETRY_STALE, and GAME_NOT_RUNNING; preserve existing negative game/connector indicators. Unknown error codes and CONTROL_UNAVAILABLE alone do not veto telemetry. Versions 1.0–1.2 and v1.3 reports without a source timestamp are withheld. Local 250 ms expiry, clock faults or rollback, negotiated-version agreement, source replay, clock-epoch identity, WPF, and in-game behavior remain unresolved. (Edited by: OpenAI-Codex_Responsible: Source_Code; Edited by: OpenAI-Codex_ownership_review)
- Share the navigation clock history with MainWindow status-freshness checks and navigation-timer updates, including expired status; latch QPC sampling exceptions until the window is recreated. This supersedes the earlier exception and expired-timer limitation, but covers only observed samples and can hide navigation even while no status is present. Copy adds no clock sample; sampling gaps, dispatcher delays, other telemetry values, version agreement, and message ordering remain unresolved. WPF and in-game behavior remain unverified. (Edited by: OpenAI-Codex_Responsible: Source_Code; Edited by: OpenAI-Codex_desktop_review)
- Latch navigation unavailable when its display observes zero or backwards QPC, including with no status; preserve that fault across status clearing and allow equal readings. A new window starts with no previous clock history. Clock exceptions before Render and unsampled expired-status intervals are not latched; connection or message ordering, still-fresh old data, speed, speed limit, and distance are not protected by this change. WPF and in-game behavior remain unverified. (Edited by: OpenAI-Codex_Responsible: Source_Code; Edited by: OpenAI-Codex_desktop_review)
- Withhold navigation in the isolated presentation model unless whole-snapshot timing is verified within the limit; preserve raw reports and the existing navigation-only expiry watermark. Under a trusted, same-boot monotonic clock, an earlier source is also expired by time. Version agreement, source ordering, conflicting reported age, cross-epoch identity, and WPF and in-game behavior remain unresolved; the model is not connected to the UI. (Edited by: OpenAI-Codex_Responsible: Source_Code; Edited by: OpenAI-Codex_desktop_review)
- Require the whole-telemetry snapshot timestamp to match the navigation sample before displaying navigation time. This does not resolve clock-rollback replay, version mismatch, or other numeric displays; WPF and in-game behavior remain unverified. (Edited by: OpenAI-Codex_Responsible: Source_Code; Edited by: OpenAI-Codex_desktop_review)
- Prevent concurrent ControlSession starts from launching more than one worker and avoid joining a worker before it starts. A late-starting worker or in-flight pipe operation may still outlive close. (Edited by: OpenAI-Codex_resume_ui; OpenAI-Codex_Responsible: Source_Code)
- Check the stop flag under the session lock after `ControlClient.connect()` returns and before publishing the client or starting its heartbeat; if stop is already set at that check, the existing `finally` path closes the client. This does not cancel an in-flight connect or read, stop a neutral send already in progress, cover stop set after the check, eliminate reconnect-generation races, or retire native OVERLAPPED I/O. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Withhold the isolated presentation decision's speed, speed-limit, and distance for unknown or expired snapshot timing, including legacy reports without a verifiable source time; retain the raw service report without displaying it as filtered output. The model remains disconnected from the UI, its checks are registered, and complete checks and CI have not been run for this change. Within-limit snapshot timing does not establish individual-channel freshness; navigation-only replay and session, version, and clock-epoch trust remain unresolved. (Edited by: OpenAI-Codex_resume_ui; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Strengthen packed-command and timestamp memory ordering within the native revision protocol; serialized writers and no revision wrap during a read remain assumptions, and in-flight neutralization and shutdown are not proven atomic. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Resample the v1.3 event cadence clock after a potentially blocking native-status read; service scheduling does not guarantee delivery time. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Clear positive claims from neutral disengage commands, preserve observed manual input, and hide or clear cached control status earlier during stop or read failure; manual latch, reconnect, and in-flight races remain. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Read one published status timestamp and capabilities pair in the ControlClient's final engage check; this does not resolve old-reader reconnect races, all clock rollback, or post-transmission expiry. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Recheck frame and native-control observations when constructing status events and direct responses, including after blocking operations; expired frame claims fail closed and service-local candidates are revalidated after inference. Direct runtime calls and post-send freshness remain separate limitations. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Recheck direct DriverAssistRuntime candidates against frame and telemetry source times at entry, after inference, and after command computation; stale or invalid inputs return neutral while preserving observed manual input. This supersedes the earlier direct-call limitation; post-return and transport freshness remain separate limitations. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Track a per-instance clock high-water mark and latch clock exceptions, invalid samples, and regressions. Previously admitted in-flight calls may still invoke the clock after a fault, but their samples are rejected if the fault is latched at publication; out-of-order concurrent samples can conservatively fault the instance, and recreation resets its state. The final-check-to-return, IPC, and native-use window and game behavior remain unverified. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Guard the research-only clock candidate builder with the exact pre-fix SHA-256, rejecting changed or already-fixed sources to prevent duplicate candidate insertion. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Check native status freshness against the command timestamp before an engage attempt; this isolated client check does not resolve all clock rollback or cross-lock ordering cases, and production authorization remains disabled. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Label displayed and copied perception values as last reported with unknown current freshness, and show unavailable observations for invalid or over-age frames and unverified inactive input. Real WPF presentation and game behavior remain unverified. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Recalculate telemetry snapshot age while constructing status responses and keep the `get_status` and `disengage` state revision consistent with changes in the emitted state or error; this does not prove display-time or individual-channel freshness. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Parse the optional v1.3 telemetry snapshot timestamp; treat a missing or invalid timestamp, or one after the status envelope, as unknown, and treat contradictory telemetry and navigation timestamps as unknown. Parsing does not add display-time telemetry expiry or establish individual-channel freshness. (Edited by: OpenAI-Codex_resume_ui; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Supersede the earlier clock-fault replay example: while a clock fault is latched, the isolated presentation model withholds the decision's speed, speed-limit, and distance values while retaining the raw service report. The model is not connected to the UI; its checks are registered, but the complete checks and CI have not been run for this change. Replay risks involving unknown sources and other trusted-clock cases remain, and WPF and in-game behavior are unverified. (Edited by: OpenAI-Codex_resume_ui; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Preserve the validated native image timestamp through perception publication and reject source-time rollback across mapping closure; native capture, focus history, and game behavior remain unverified. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Reject fresh-perception safety claims from expired, invalid, or future frame timestamps while conservatively retaining an asserted manual-input observation. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Updated remaining GitHub account references from SpaceSquare640 to KingsleyHK0323 while preserving repository names and URL suffixes. (OpenAI-Codex; Edited by: OpenAI-Codex_Responsible: Source_Code; OpenAI-Codex_Source_Code)
- Native and WPF named-pipe peer-image checks now canonicalize with the normalized NT volume path, which remains available when DOS volume-name lookup is denied; exact image-path and same-user SID checks remain required. (OpenAI-Codex_Responsible: Source_Code)
- The Physical Input pipe retains a current-user-only ACL and rejects remote clients; exact peer image and same-user SID authentication remain required. (OpenAI-Codex_Responsible: Source_Code)
- The native keyboard monitor now treats a zero-only `GetAsyncKeyState` scan as indeterminate and fail-closed; only an observed high-order key-down bit establishes current keyboard activity. (OpenAI-Codex_Responsible: Source_Code)
- Updated the Control.v1 cross-process smoke client to send required v1.1 safety claims so the native test exercises server-side fail-closed gates. (OpenAI-Codex_Responsible: Source_Code)
- Decoupled the neutral Control.v1 heartbeat from status reads and capped it at a 50 ms interval to prevent status updates from driving command traffic. (OpenAI-Codex_Responsible: Source_Code)
- Native UI authorization now fails closed; WPF input-monitor health remains unavailable until physical-device coverage is validated. Corrected Raw Input mouse-button release tracking. (OpenAI-Codex_Responsible: Source_Code)
- Documented the current fixed 0.30 steering cap and marked speed-dependent steering calibration as unfinished. (OpenAI-Codex_Responsible: Source_Code)
- Linked the perception mapping contract from the shared IPC overview and architecture; documented capture, controller-coverage, and detector-validation limits. (OpenAI-Codex_Responsible: Source_Code)
- Set `ETS2AP_TEST_PYTHON` from the configured Python installation for native Control.v1 smoke tests in CI and release builds. (OpenAI-Codex_Responsible: Source_Code)
- The MSI license text conversion now removes triple-star emphasis markers and rejects leftover asterisks. (OpenAI-Codex_Responsible: Source_Code)
- The application source code and software use the PolyForm Noncommercial License 1.0.0; website content remains CC BY-NC-SA 4.0 and website source code uses PolyForm Noncommercial License 1.0.0. The connector ZIP carries the SCS SDK MIT notice. (OpenAI-Codex_Responsible: Source_Code)

## [0.0.1] - 2026-10-25

### Added
- Windows x64 release packaging for the WPF app and native connector, with a versioned connector ZIP, an MSI installer, and a CI install/uninstall smoke test. (OpenAI-Codex_Responsible: Source_Code)
- Setup can download the published connector ZIP from GitHub, verify the release and DLL digests, and install supported DLLs into the selected ETS2 plugins folder with an elevation prompt and backups. (OpenAI-Codex_Responsible: Source_Code)
- One-command Phase 0 in-game steering probe with continuous parked-state checks for simple automatic transmission, signed pulse verification, neutral-output acknowledgement, and offline self-test. (OpenAI-Codex_Responsible: Source_Code)
- Phase 0 probe accepts an explicit output directory and uses fresh telemetry rather than process enumeration to validate game/plugin activity. (OpenAI-Codex_Responsible: Source_Code)
- Development Python UI status service and WPF named-pipe status display with bounded framing, peer-image checks, and offline protocol checks; engagement remains disabled until native control integration. (OpenAI-Codex_Responsible: Source_Code)
- Headless WPF UI checks for localized resources, theme resources and contrast, preferences, and navigation state; CI runs them explicitly. (OpenAI-Codex_Responsible: Source_Code)
- Initial .NET 10 WPF desktop UI preview with Overview, Setup, Settings, and Activity screens; localizable English resources, theme preferences, high contrast support, and keyboard navigation. (OpenAI-Codex_Responsible: Source_Code)
- Refined desktop navigation focus and accessibility labels, and fixed the sidebar footer placement. (OpenAI-Codex_Responsible: Source_Code)
- Repository initialized: `.gitignore`, README, LICENSE (CC BY-NC-SA 4.0), NOTICE. (Anthropic-Claude_Code)
- Development guidelines: `AGENTS.md`, `CONTRIBUTING.md`, `docs/ARCHITECTURE.md`, task issue template, `.gitattributes`. (Anthropic-Claude_Code)
- GitHub Actions: secret scan (gitleaks), CI (C++ / Python / .NET 10, auto-skip until modules exist), dependency license check, Change Log sync to website, release skeleton; Dependabot for Actions. (Anthropic-Claude_Code)
- Versioned v1 IPC specifications for telemetry, control, and UI, including the UI JSON Schema. (OpenAI-Codex_Responsible: Source_Code)
- Dependabot npm updates targeting the website branch; major updates of typescript and astro are ignored. (OpenAI-Codex_Responsible: Source_Code)
- Release notes are built from the matching Change Log.md section with a fixed contributors block, a comparison link, and a preview-only manual run; extraction and validation scripts with local tests; Actionlint workflow on Source_Code. (OpenAI-Codex_Responsible: Source_Code)
- Phase 0 feasibility spike for the SCS SDK Input API (test plugin with scripted input injection, telemetry and timing logs, and an offline host harness) and the vendored SCS SDK 1.16 headers (MIT) in `third_party/scs_sdk`. (OpenAI-Codex_Responsible: Source_Code)
- Native telemetry writer: `telemetry_core` library (layout, conversions, validity groups, moving_backward hysteresis, seqlock, Windows shared-memory owner), the SCS SDK plugin glue exporting `scs_telemetry_init` and `scs_telemetry_shutdown`, a minimal in-repo test framework, and writer-to-reader round-trip tests. (OpenAI-Codex_Responsible: Source_Code)

### Changed
- Correction: The next two entries describe changes under `[Unreleased]`, not version 0.0.1. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Preserve the validated native image timestamp through perception publication and reject source-time rollback across mapping closure; native capture, focus history, and game behavior remain unverified. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Reject fresh-perception safety claims from expired, invalid, or future frame timestamps while conservatively retaining an asserted manual-input observation. (OpenAI-Codex_Source_Code; Edited by: OpenAI-Codex_Responsible: Source_Code)
- Create a per-machine advertised Start Menu shortcut from the installed UI executable, excluding it from wildcard harvesting to avoid duplicate file components. (OpenAI-Codex_Responsible: Source_Code)
- Fixed PowerShell interpolation of non-ASCII license characters so release packaging succeeds under StrictMode. (OpenAI-Codex_Responsible: Source_Code)
- License Check now audits .NET packages and uses exact-version MS-RL overrides for the two approved CI-only WiX packages whose NuGet metadata lacks SPDX expressions. (OpenAI-Codex_Responsible: Source_Code)
- Connector installation locks the selected local directory chain, rejects reparse points, verifies persistent backups, and restores through a fresh temporary file. (OpenAI-Codex_Responsible: Source_Code)
- Enabled Python CI for the existing package and tests without installing unused development dependencies. (OpenAI-Codex_Responsible: Source_Code)
- Hardened the Phase 0 Spike by retaining semantic input descriptors for the device lifetime and logging CSV write failures before disabling the affected stream. (OpenAI-Codex_Responsible: Source_Code)
- Changed the Phase 0 Spike default to the SCS semantical input device, which maps configured game mixes without a player binding UI; mix support still requires verification per ETS2 profile. (OpenAI-Codex_Responsible: Source_Code)
- Restored the generic `ETS2AP Spike` device alongside the no-bind semantic device by default, so existing ETS2 profiles recognize the assigned device while semantic input remains available. (OpenAI-Codex_Responsible: Source_Code)
- Diagnosed the Phase 0 in-game generic steering probe: axis binding is required, and the tested profile maps positive Spike steering to negative game steering. The current source reverses the generic virtual-axis value, identifies polarity mismatches, and steps the ramp to limit the observed callback surge; these fixes still require game verification. (OpenAI-Codex_Responsible: Source_Code)
- Routed Phase 0 semantical steering, forward, and backward float inputs to their corresponding scripted values and recorded actual steering-event emission; game-side mix names remain unverified. (OpenAI-Codex_Responsible: Source_Code)
- Retained the SDK log callback by value so telemetry callbacks do not access initialization parameters after init. (OpenAI-Codex_Responsible: Source_Code)
- Agent signature in `AGENTS.md` set to `OpenAI-Codex_Responsible: Source_Code`; reporting format added. (Anthropic-Claude_Code)
- Linked the architecture IPC table to the shared contract specifications. (OpenAI-Codex_Responsible: Source_Code)
- Applied verified SDK channel names and coordinate conventions to the telemetry contract; steering is positive left. (OpenAI-Codex_Responsible: Source_Code)
- Hardened IPC specifications for seqlock ordering, 4096-byte mapping ownership and latest-callback validity, writer restart, overlapped pipe I/O and peer validation, control status state machine, UI parsing and state_revision, and moving_backward hysteresis. (OpenAI-Codex_Responsible: Source_Code)
- Removed MPL-2.0 from the dependency license-check allow-list. (OpenAI-Codex_Responsible: Source_Code)
- Release and Sync Docs workflows use least-privilege permissions; Change Log.md is validated before it is synced to the website; releases are restricted to tags on Source_Code; `generate_release_notes` is no longer used. (OpenAI-Codex_Responsible: Source_Code)
- CI module detection no longer uses `ls | grep` and writes its outputs in one block, which fixes the Actionlint shellcheck findings. (OpenAI-Codex_Responsible: Source_Code)
- Release packages are now the connector ZIP and the MSI installer; the additional installer wrapper was removed because its failures could not be diagnosed. (OpenAI-Codex_Responsible: Source_Code)

## [0.0.3] - 2026-10-25

### Added
- The WPF app starts the bundled Python UI status service from the installed runtime, terminates it on app exit, and allows one automatic restart after an unexpected process exit. The MSI now includes the Python modules and validates their embedded-runtime import and install paths; Control.v1 engagement remains unavailable. (OpenAI-Codex_Responsible: Source_Code)
- The production SCS plugin now registers a semantic steering/forward/brake input device without requiring player-side axis binding; native output starts neutral and fails closed on invalid, disengaged, or stale commands. ETS2 profile mix support remains **[VERIFY]**. (OpenAI-Codex_Responsible: Source_Code)
- Added a native Control.v1 core for packet validation, status encoding, 100 ms watchdog expiry logic, neutral re-arm, manual-override latching, safety gates, brake priority, and slew limits. The host must schedule `Tick` independently of pipe I/O; braking cuts applied throttle immediately, throttle stays zero until applied brake returns to zero, and a reduced steering cap immediately bounds output. Command packet transport is implemented, but end-to-end engagement and game-control integration remain unavailable. (OpenAI-Codex_Responsible: Source_Code)
- Added a native plugin host that runs the Control.v1 watchdog every 10 ms independently of command input, publishes only engaged snapshots to the SCS semantic input device, and keeps every non-engaged state neutral. The production manual-input detector remains unconnected. (OpenAI-Codex_Responsible: Source_Code)
- Added the native Control.v1 named-pipe server and Python client: current-user DACL, remote-client rejection, canonical peer image and SID validation, overlapped transport, separate command/status I/O, neutral reconnect handshake, strict status validation, and a 100 ms status-frame deadline. Engage remains denied until independent telemetry, speed-limit, UI-authorization, and physical-input safety gates are wired. (OpenAI-Codex_Responsible: Source_Code)
- Bundled the pinned CPython 3.13.17 x64 embeddable runtime and its license in the MSI, and registered the per-machine install root used by the native Control.v1 peer check. The WPF app launches the status-only Python service; the Control.v1 client is not connected to the UI authorization or safety-gate workflow. (OpenAI-Codex_Responsible: Source_Code)

### Changed
- Licensed the application source code and software under PolyForm Noncommercial License 1.0.0. The MSI includes the full license and NOTICE; the connector manifest identifies the license and copyright, and the ZIP carries the SCS SDK MIT notice. Previous release tags retain their existing license files. (OpenAI-Codex_Responsible: Source_Code)
- Formatted the MSI license agreement as plain text and reserved Control.v1 command sequence numbers before writing to prevent acknowledgements from racing ahead of the sender state. (OpenAI-Codex_Responsible: Source_Code)
- Updated native and Python documentation to describe the new Control.v1 transport, bundled runtime path, and remaining service-launch and safety-gate limitations. (OpenAI-Codex_Responsible: Source_Code)
- Release packaging uses a version-specific WiX intermediate directory so stale MSI build state cannot suppress output for a new version. (OpenAI-Codex_Responsible: Source_Code)
- This release is an installation and telemetry integration preview. Automatic driving remains disabled until the production safety gates and Python Control.v1 client are connected; semantic input mix support still requires in-game verification. (OpenAI-Codex_Responsible: Source_Code)

## [0.0.2] - 2026-10-25

### Changed
- Clarified live game telemetry, connector, control-service, and ETA availability in the WPF UI; added session-only status activity, screen-reader notifications, copyable diagnostic summaries, and connector installation progress feedback. (OpenAI-Codex_Responsible: Source_Code)

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->
