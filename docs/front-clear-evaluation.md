# Evaluating front-clear predictions

At 160 by 90, the prototype also examines the central strip between the lane markings measured at rows 50, 55 and 59. Its horizontal bounds stay inside both markings at all three rows. Missing marking pairs or insufficient interior width yield an unknown result when the near checks are clear. Areas above row 50 and outside the sampled strips remain unobserved. A low-texture obstacle can resemble open pavement. The public build still requires independently labelled gameplay scenes to establish detection performance.

<!-- Edited by: OpenAI-Codex_driver_authorization -->

Use independently labelled ETS2 scenes to measure when the current detector reports a blocked lane as clear. Retain the original RGB24 capture at the same 160 by 90 resolution and channel order used by the service. Record the game version, weather, lighting, camera, traffic and device configuration alongside the dataset.

Create a UTF-8 CSV manifest with the header `frame,expected`. Each row names a unique raw RGB file relative to the manifest and labels the scene `clear` or `blocked`. Include both labels. Use only frames for which a human reviewer can establish the label independently of the detector.

The evaluator rejects identical RGB pixels under different filenames and gives the two CSV line numbers. Keep comparable runs from the same drive together when selecting validation scenes. Adjacent frames can depict the same traffic even when their bytes differ. (Edited by: OpenAI-Codex)

With the installed app providing perception and ETS2 open, use `python -B python/tests/sample_game_frame.py example.rgb`, then return focus to the game within ten seconds. The tool reads the existing perception mapping and saves one valid, focused sample to a new file. Inspect the saved frame before labelling it. Each file contains 43,200 bytes; capture is manual and sends no driving commands.

From the source checkout, run `python -B python/tests/evaluate_front_clear.py path/to/manifest.csv`. The JSON report counts clear, blocked and unknown predictions separately for each label and lists every blocked scene reported as clear. Exit code 2 indicates invalid input. For valid input, a false-clear prediction takes precedence and returns 1. Otherwise, if either label has zero correct predictions, the result is inconclusive (3). A result of 0 means the supplied sample showed at least one correct prediction for each label and no false-clear prediction. Review all counts, including unknowns, and scene coverage before drawing a conclusion about game performance.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->
