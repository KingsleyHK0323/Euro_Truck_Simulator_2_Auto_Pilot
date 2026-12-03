# Evaluating front-clear predictions

At 160 by 90, the prototype also examines the central strip between the lane markings measured at rows 50, 55 and 59. Its horizontal bounds stay inside both markings at all three rows. Missing marking pairs or insufficient interior width yield an unknown result when the near checks are clear. Areas above row 50 and outside the sampled strips remain unobserved. A low-texture obstacle can resemble open pavement. The public build still requires independently labelled gameplay scenes to establish detection performance.

<!-- Edited by: OpenAI-Codex_driver_authorization -->

Use independently labelled ETS2 scenes to measure when the current detector reports a blocked lane as clear. Retain the original RGB24 capture at the same 160 by 90 resolution and channel order used by the service. Record the game version, weather, lighting, camera, traffic and device configuration alongside the dataset.

Create a UTF-8 CSV manifest with the header `frame,expected`. Each row names a unique raw RGB file relative to the manifest and labels the scene `clear` or `blocked`. Include both labels. Use only frames for which a human reviewer can establish the label independently of the detector.

The evaluator rejects identical RGB pixels under different filenames and gives the two CSV line numbers. Keep comparable runs from the same drive together when selecting validation scenes. Adjacent frames can depict the same traffic even when their bytes differ. (Edited by: OpenAI-Codex)

With the installed app providing perception and ETS2 open, use `python -B python/tests/sample_game_frame.py example.rgb`, then return focus to the game within ten seconds. The tool reads the existing perception mapping and saves one valid, focused sample to a new file. Inspect the saved frame before labelling it. Each file contains 43,200 bytes; capture is manual and sends no driving commands.

From the source checkout, run `python -B python/tests/evaluate_front_clear.py path/to/manifest.csv`. The JSON report counts clear, blocked and unknown predictions separately for each label and lists every blocked scene reported as clear. Exit code 2 indicates invalid input. For valid input, a false-clear prediction takes precedence and returns 1. Otherwise, if either label has zero correct predictions, the result is inconclusive (3). A result of 0 means the supplied sample showed at least one correct prediction for each label and no false-clear prediction. Review all counts, including unknowns, and scene coverage before drawing a conclusion about game performance.

## Compare camera and game evidence

The service reads an existing `Local\ETS2LATraffic` Windows mapping when a compatible game-side provider is present. It uses the public vehicle layout and the same 39 complete entries read by the pinned upstream consumer. The feed carries no producer identity, version, sequence or observation timestamp. Two identical copies and a locally observed change within 150 ms are required before it can raise a warning. A stopped queue may produce no warning once the feed stops changing. [Provider layout](https://github.com/ETS2LA/plugin/blob/31f1cf1406d03f0d647a10c72887eaab5c2a748e/src/core.hpp) · [Reference consumer](https://github.com/ETS2LA/ETS2LA/blob/3dfa5bd642b33181ed81a0fb7b8de7267bb3ea20/ETS2LA.Game/SDK/Traffic.cs).

Only centers inside a strip extending 40 m ahead, 1.5 m to each side and 3 m vertically qualify. This approximation can miss cut-ins and vehicles around bends or include a vehicle on another road. To display a vehicle warning, the local traffic read must finish within 50 ms of both source timestamps. A late warning still withholds visual clearance until both inputs advance past the read. A camera obstruction continues to count even when the traffic feed is absent. Neither source has been calibrated to establish clearance in a real ETS2 session.

Capture both observations with `python -B python/tests/sample_game_frame.py --scene --with-traffic target.zip`. Inspect them with `python -B python/tests/compare_scene_road.py target.zip`. The RGB pixels, truck placement, read time and possible-vehicle observation stay together. A missing signal is recorded as unknown. Independently label the scene before consulting the output.

For a separate check of road direction, capture the same lane and direction on two manual passes of the same map build. Capture each reference file with `python -B python/tests/sample_game_frame.py --scene example.zip`. Supply a target from one pass and two or more reference scenes in travel order from the other with `python -B python/tests/compare_scene_road.py target.zip reference1.zip reference2.zip`. The JSON reports the image-space lane angle separately from the world-space track tangent and lateral offset. A junction, different elevation, reverse pass or ambiguous match can leave the track unknown. The reference describes the path driven on that pass. It supplies no current traffic state or camera calibration.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->
<!-- Edited by: OpenAI-Codex -->

## Check a traffic light

Use `--scene --with-signals` to record the optional signal feed alongside the image, and add `--with-traffic` to record the vehicle feed too. In the comparison report, `signals` separates the image candidate from the game's possible red ahead. Unknown covers absent or expired evidence. Label which approach the camera actually faces, the color visible to the player, and whether a cross-traffic lamp is also in view. Store the game build and map or mod version with that label.

For a camera-only benchmark, create a CSV with the same `frame,expected` header using both `red_visible` and `no_visible_red` labels. Exclude images whose signal color cannot be established independently. Run `python -B python/tests/evaluate_front_clear.py --red-signals manifest.csv` on the corresponding raw frames. The report names misses and false warnings separately. Exit code 1 indicates a false warning, 2 invalid input, and 3 one or more misses without a false warning. Zero describes only the supplied sample.

The compatible signal mapping has 40 records. Positions combine local coordinates with 512 m map sectors. Each observed light must change to red or show a decreasing red countdown before the service will warn. Changes in other lights cannot refresh its 150 ms allowance. The search covers up to 40 m straight ahead, 6 m to each side and a lamp elevation between 1 m below and 8 m above the truck position. Signals facing cross traffic and separate signal heads for turning traffic can fall inside this area. The available fields give no lane assignment, phase permission, publisher timestamp or game-process identity. [Signal layout](https://github.com/ETS2LA/plugin/blob/31f1cf1406d03f0d647a10c72887eaab5c2a748e/src/core.hpp#L150-L172) · [Position and signal states](https://github.com/ETS2LA/ETS2LA/blob/3dfa5bd642b33181ed81a0fb7b8de7267bb3ea20/ETS2LA.Game/SDK/Semaphores.cs).

## Reproduce the held-out signal check

The manifest below uses public ETS2 screenshots from [ETS2LA's dataset at revision fcdc36b](https://huggingface.co/datasets/ETS2LA/ets2-object-detection-2k/tree/fcdc36b62a0078e62ba7c7cf7ca6d4fe5a938041/images/train). Each RGB file corresponds to the PNG with the same stem under `images/train/`. Convert the original 1920 by 1080 PNG to RGB and resize to 160 by 90 using Pillow's `Image.Resampling.NEAREST`. Save the raw RGB bytes at the manifest path and use `--red-signals` as above. The SHA-256 of the concatenated binary SHA-256 digests of those RGB files, in the listed order, is `4cd2b84a9bb84d23b96ab6244c99423c75a780899114bca48d81c4548406ed70`.

The dataset's stoplight annotations were used to find candidate scenes. A reviewer labelled the visible colors before running the detector. Red means that a vehicle traffic light displays red somewhere in the view. A side-facing light can count. Ten seconds on either side of both development frames were excluded by filename timestamp. The screenshots can still depict the same drive and provide no synchronized game-side signal records.

```csv
frame,expected
train/data_1780145962_08.rgb,no_visible_red
train/data_1780232070_81.rgb,no_visible_red
train/data_1780232269_0.rgb,no_visible_red
train/data_1780232302_11.rgb,no_visible_red
train/data_1780232344_31.rgb,no_visible_red
train/data_1780232432_38.rgb,red_visible
train/data_1780232489_19.rgb,no_visible_red
train/data_1780232608_61.rgb,no_visible_red
train/data_1780232671_55.rgb,no_visible_red
train/data_1780232681_57.rgb,no_visible_red
train/data_1780232756_25.rgb,red_visible
train/data_1780234837_42.rgb,no_visible_red
train/data_1780234850_37.rgb,red_visible
```

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex -->

In this manifest the 160 by 90 detector returned unknown for all three visible reds and all ten non-red controls. In the largest annotated signal box of each red scene, centre-sampling left respectively one, zero and one strong red pixel. The corresponding original PNG boxes contained 141, 22 and 99. Here a strong red pixel has a red channel of at least 160 and at least twice both other channels. These counts help explain missed distant lights. They do not measure the game feed, which was absent from the screenshots.
