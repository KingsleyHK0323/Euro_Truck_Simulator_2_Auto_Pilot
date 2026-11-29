# Evaluating front-clear predictions

Use independently labelled ETS2 scenes to measure when the current detector reports a blocked lane as clear. Retain the original RGB24 capture at the same 160 by 90 resolution and channel order used by the service. Record the game version, weather, lighting, camera, traffic and device configuration alongside the dataset.

Create a UTF-8 CSV manifest with the header `frame,expected`. Each row names a unique raw RGB file relative to the manifest and labels the scene `clear` or `blocked`. Include both labels. Use only frames for which a human reviewer can establish the label independently of the detector.

From the source checkout, run `python -B python/tests/evaluate_front_clear.py path/to/manifest.csv`. The JSON report counts clear, blocked and unknown predictions separately for each label and lists every blocked scene reported as clear. Exit code 1 means at least one false-clear prediction, 2 indicates an input error, and 0 means no false-clear prediction in the supplied sample. A dataset can yield only unknown predictions and still return 0. Review the full counts and coverage before drawing a conclusion.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->
