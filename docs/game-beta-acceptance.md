# ETS2 public beta acceptance

Record the candidate commit, installer and connector SHA-256, ETS2 build, Windows version, input device, bindings and game profile used for each result. Run on an authorized game test host with a separate test profile. Leave an untested device or configuration explicitly unverified.

| Check | Required observation |
| --- | --- |
| Install and start | Windows Installer installs the app. ETS2 loads the matching connector DLL. The desktop app identifies the game and shows changing telemetry in the test drive. |
| Input coverage | With each supported device, observe actual steering, throttle, brake, key release and unplug events. An unsupported or missing device blocks engagement. |
| Perception | Compare captured frames against independent labels for a clear lane, stopped traffic, bends, low light and obstructed views. Record false-clear and unknown results using the [frame evaluation procedure](front-clear-evaluation.md). |
| Explicit engagement | Without a player request, controls stay neutral. With fresh validated inputs and a player request, record both the acknowledged native state and the actual steering and pedal response in the simulator. |
| Takeover and loss | Exercise manual input, focus loss, pause, stale capture, and service or connector disconnect independently. Capture the time from each event to neutral output and the observed game response. |
| Restart | After reconnecting or restarting ETS2, verify that control stays neutral until a new explicit request. Verify telemetry recovers and that an old request cannot re-engage. |

Keep the results with the candidate's exact identity. Remote package installation and synthetic control tests are recorded separately. Publish a stable numeric tag only after the target functionality has passed its game checks. Verify the public release has both versioned assets, a nonempty tag, `draft=false` and `prerelease=false`.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->
