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

The straight, level warning strip extends 40 m along the truck's heading, 1.5 m to each side and 3 m above and below the truck's reported position. A vehicle or trailer can warn when its center is inside the strip or when its oriented bounding box extends into it. Touching a face or corner alone adds no warning. For a body with any dimension over 40 m, only its reported center is used. The provider reports separate world centers and rotations for the tractor and each counted trailer. The strip can miss a vehicle around a bend or on a slope, and it can include traffic on a crossing road. [Provider vehicle and trailer records](https://github.com/ETS2LA/plugin/blob/31f1cf1406d03f0d647a10c72887eaab5c2a748e/src/processing/traffic.cpp#L316-L355).

To display a vehicle warning, the local traffic read must finish within 50 ms of both source timestamps. A late warning still withholds visual clearance until both inputs advance past the read. A camera obstruction continues to count even when the traffic feed is absent. Neither source has been calibrated to establish clearance in a real ETS2 session.

Capture both observations with `python -B python/tests/sample_game_frame.py --scene --with-traffic target.zip`. Inspect them with `python -B python/tests/compare_scene_road.py target.zip`. The RGB pixels, truck placement, read time and possible-vehicle observation stay together. A missing signal is recorded as unknown. Independently label the scene before consulting the output.

For a separate check of road direction, capture the same lane and direction on two manual passes of the same map build. Capture each reference file with `python -B python/tests/sample_game_frame.py --scene example.zip`. Supply a target from one pass and two or more reference scenes in travel order from the other with `python -B python/tests/compare_scene_road.py target.zip reference1.zip reference2.zip`. The JSON reports the image-space lane angle separately from the world-space track tangent and lateral offset. A junction, different elevation, reverse pass or ambiguous match can leave the track unknown. The reference describes the path driven on that pass. It supplies no current traffic state or camera calibration.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->
<!-- Edited by: OpenAI-Codex -->

## Check a traffic light

Use `--scene --with-signals` to record the optional signal feed alongside the image, and add `--with-traffic` to record the vehicle feed too. In the comparison report, `signals` separates the image candidate from the game's possible red ahead. Unknown covers absent or expired evidence. Label which approach the camera actually faces, the color visible to the player, and whether a cross-traffic lamp is also in view. Store the game build and map or mod version with that label.

For a camera-only benchmark, create a CSV with the same `frame,expected` header using both `red_visible` and `no_visible_red` labels. Exclude images whose signal color cannot be established independently. Run `python -B python/tests/evaluate_front_clear.py --red-signals manifest.csv` on the corresponding raw frames. The report names misses and false warnings separately. Exit code 1 indicates a false warning, 2 invalid input, and 3 one or more misses without a false warning. Zero describes only the supplied sample.

The compatible signal mapping has 40 records. Positions combine local coordinates with 512 m map sectors. Each observed light must change to red or show a decreasing red countdown before the service will warn. Changes in other lights cannot refresh its 150 ms allowance. The search covers up to 40 m straight ahead, 6 m to each side and a lamp elevation between 1 m below and 8 m above the truck position. Signals facing cross traffic and separate signal heads for turning traffic can fall inside this area. The available fields give no lane assignment, phase permission, publisher timestamp or game-process identity. [Signal layout](https://github.com/ETS2LA/plugin/blob/31f1cf1406d03f0d647a10c72887eaab5c2a748e/src/core.hpp#L150-L172) · [Position and signal states](https://github.com/ETS2LA/ETS2LA/blob/3dfa5bd642b33181ed81a0fb7b8de7267bb3ea20/ETS2LA.Game/SDK/Semaphores.cs).

Use `--scene --with-signal-detail` to save the optional upper-center crop alongside the base frame. Combine it with `--with-signals` for the independent game feed. In the comparison report, `signals.base_image_possible_red` and `signals.detail_image_possible_red` report the views separately. `signals.detail_image_available` records whether detail was present. Older scenes remain readable.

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

## Reproduce the same-frame signal comparison

The three manifests below identify 56 screenshots that were withheld from detail-detector development. The first 28 had been labelled for earlier work. The next 13 were newly labelled. A further 15 were selected and labelled after the detector was frozen. Three different development images, including `train/data_1780232432_38` from the earlier base-only experiment, are excluded. The source is a single public dataset, so these results describe the listed images and can include related views from the same drive. There is no synchronized game-side signal feed. [Original ETS2LA PNGs at the pinned revision](https://huggingface.co/datasets/ETS2LA/ets2-object-detection-2k/tree/fcdc36b62a0078e62ba7c7cf7ca6d4fe5a938041/images).

| Evaluation images | Visible red | Warnings from base alone | Warnings using both image sizes | Misses using both | False warnings / images without visible red |
|---|---:|---:|---:|---:|---:|
| Previously labelled, withheld | 6 | 0 | 3 | 3 | 0 / 22 |
| Newly labelled, withheld | 4 | 0 | 1 | 3 | 0 / 9 |
| Additional camera check | 5 | 0 | 1 | 4 | 0 / 10 |
| Total | 15 | 0 | 5 | 10 | 0 / 41 |

Candidate selection used public stoplight annotations. Colors were labelled from the original PNGs before measuring the detector. Unreadable colors were left out. The label describes a visible red vehicle signal anywhere in the view, which may govern a crossing lane. The camera warning can miss lights outside the fixed crop and lights with insufficient visible housing. These images establish neither permission to drive nor the detector's error rate in traffic.

Save each manifest as a separate CSV. Use a working directory containing the original PNGs under `images/train/` or `images/val/`. The following offline example uses Pillow to produce the two raw inputs from each original capture. The app and the evaluator both run without Pillow.

```python
import csv
from hashlib import sha256
from pathlib import Path

from PIL import Image

manifest = Path("manifest.csv")
digest = sha256()
with manifest.open(encoding="utf-8", newline="") as stream:
    for row in csv.DictReader(stream):
        base, detail = (manifest.parent / row[key] for key in ("frame", "detail"))
        original = manifest.parent / "images" / Path(row["frame"]).with_suffix(".png")
        with Image.open(original) as png:
            assert png.size == (1920, 1080)
            rgb = png.convert("RGB")
            base_pixels = rgb.resize((160, 90), Image.Resampling.NEAREST)
            virtual = rgb.resize((1280, 720), Image.Resampling.NEAREST)
            crop = virtual.crop((256, 32, 1024, 352))
        base.parent.mkdir(parents=True, exist_ok=True)
        for path, pixels in ((base, base_pixels), (detail, crop)):
            data = pixels.tobytes()
            with path.open("xb") as output:
                output.write(data)
            digest.update(sha256(data).digest())
print(digest.hexdigest())
```

Run `python -B python/tests/evaluate_front_clear.py --red-signals path/to/manifest.csv` from the source checkout. Each manifest returns exit code 3 because some reds were missed. `image_sources` reports warnings, misses, false warnings and missing inputs for each image size. A blank detail column explicitly selects the base alone.

**Previously labelled manifest.** Expected digest `7f5641687c387cc18f7f3139d52434febf6ffc2f26028d3f545d9abe5804e340`.

```csv
frame,detail,expected
val/data_1780232356_89.rgb,val/data_1780232356_89.detail.rgb,red_visible
val/data_1780145965_19.rgb,val/data_1780145965_19.detail.rgb,no_visible_red
val/data_1780232069_87.rgb,val/data_1780232069_87.detail.rgb,no_visible_red
val/data_1780232071_9.rgb,val/data_1780232071_9.detail.rgb,no_visible_red
val/data_1780232110_13.rgb,val/data_1780232110_13.detail.rgb,no_visible_red
val/data_1780232271_96.rgb,val/data_1780232271_96.detail.rgb,no_visible_red
val/data_1780232297_15.rgb,val/data_1780232297_15.detail.rgb,no_visible_red
train/data_1780232275_06.rgb,train/data_1780232275_06.detail.rgb,red_visible
train/data_1780232357_8.rgb,train/data_1780232357_8.detail.rgb,red_visible
train/data_1780232653_94.rgb,train/data_1780232653_94.detail.rgb,red_visible
train/data_1780232198_86.rgb,train/data_1780232198_86.detail.rgb,no_visible_red
train/data_1780232339_39.rgb,train/data_1780232339_39.detail.rgb,no_visible_red
train/data_1780232427_33.rgb,train/data_1780232427_33.detail.rgb,no_visible_red
train/data_1780232484_27.rgb,train/data_1780232484_27.detail.rgb,no_visible_red
train/data_1780232613_71.rgb,train/data_1780232613_71.detail.rgb,no_visible_red
train/data_1780232686_54.rgb,train/data_1780232686_54.detail.rgb,no_visible_red
train/data_1780232756_25.rgb,train/data_1780232756_25.detail.rgb,red_visible
train/data_1780234850_37.rgb,train/data_1780234850_37.detail.rgb,red_visible
train/data_1780145962_08.rgb,train/data_1780145962_08.detail.rgb,no_visible_red
train/data_1780232070_81.rgb,train/data_1780232070_81.detail.rgb,no_visible_red
train/data_1780232269_0.rgb,train/data_1780232269_0.detail.rgb,no_visible_red
train/data_1780232302_11.rgb,train/data_1780232302_11.detail.rgb,no_visible_red
train/data_1780232344_31.rgb,train/data_1780232344_31.detail.rgb,no_visible_red
train/data_1780232489_19.rgb,train/data_1780232489_19.detail.rgb,no_visible_red
train/data_1780232608_61.rgb,train/data_1780232608_61.detail.rgb,no_visible_red
train/data_1780232671_55.rgb,train/data_1780232671_55.detail.rgb,no_visible_red
train/data_1780232681_57.rgb,train/data_1780232681_57.detail.rgb,no_visible_red
train/data_1780234837_42.rgb,train/data_1780234837_42.detail.rgb,no_visible_red
```

**Newly labelled manifest.** Expected digest `33415d90c0877cd35ccb6cb0bc456031389483ae3e9963e14b69731f19b67bd3`.

```csv
frame,detail,expected
train/data_1780234849_48.rgb,train/data_1780234849_48.detail.rgb,red_visible
train/data_1780232067_89.rgb,train/data_1780232067_89.detail.rgb,no_visible_red
train/data_1780232098_03.rgb,train/data_1780232098_03.detail.rgb,no_visible_red
train/data_1780232300_1.rgb,train/data_1780232300_1.detail.rgb,no_visible_red
train/data_1780232342_3.rgb,train/data_1780232342_3.detail.rgb,no_visible_red
train/data_1780232606_59.rgb,train/data_1780232606_59.detail.rgb,no_visible_red
train/data_1780232614_64.rgb,train/data_1780232614_64.detail.rgb,no_visible_red
train/data_1780234838_34.rgb,train/data_1780234838_34.detail.rgb,no_visible_red
train/data_1780232273_02.rgb,train/data_1780232273_02.detail.rgb,red_visible
train/data_1780232354_86.rgb,train/data_1780232354_86.detail.rgb,red_visible
train/data_1780232754_2.rgb,train/data_1780232754_2.detail.rgb,red_visible
train/data_1780232338_29.rgb,train/data_1780232338_29.detail.rgb,no_visible_red
train/data_1780232564_1.rgb,train/data_1780232564_1.detail.rgb,no_visible_red
```

**Additional camera check.** Expected digest `644eb4841016b189eaf719aae9d2b7e621448d895f626a9e466a6371ea2ebe6d`. Two of its red frames show times outside the earlier sample periods. Three red frames are different images from approaches near earlier observations. The controls include highway scenes with tail lights, roadside signs and vehicle graphics.

```csv
frame,detail,expected
train/data_1780145755_65.rgb,train/data_1780145755_65.detail.rgb,red_visible
train/data_1780234174_41.rgb,train/data_1780234174_41.detail.rgb,red_visible
train/data_1780232273_97.rgb,train/data_1780232273_97.detail.rgb,red_visible
train/data_1780232353_77.rgb,train/data_1780232353_77.detail.rgb,red_visible
train/data_1780232758_23.rgb,train/data_1780232758_23.detail.rgb,red_visible
val/data_1780234847_44.rgb,val/data_1780234847_44.detail.rgb,no_visible_red
train/data_1780232592_53.rgb,train/data_1780232592_53.detail.rgb,no_visible_red
train/data_1780233183_67.rgb,train/data_1780233183_67.detail.rgb,no_visible_red
train/data_1780233327_33.rgb,train/data_1780233327_33.detail.rgb,no_visible_red
train/data_1780233478_05.rgb,train/data_1780233478_05.detail.rgb,no_visible_red
train/data_1780233659_72.rgb,train/data_1780233659_72.detail.rgb,no_visible_red
train/data_1780233803_34.rgb,train/data_1780233803_34.detail.rgb,no_visible_red
train/data_1780234083_53.rgb,train/data_1780234083_53.detail.rgb,no_visible_red
train/data_1780234931_68.rgb,train/data_1780234931_68.detail.rgb,no_visible_red
train/data_1780235077_16.rgb,train/data_1780235077_16.detail.rgb,no_visible_red
```

All six misses in the first two manifests contained strong red pixels inside at least one annotated signal box within the crop. The largest such count per missed frame ranged from 5 to 123, using the color threshold defined above. A separate experiment tried two diagonal offsets of the sampling grid and required both to detect a complete lamp pair before adding a warning. This recovered two of the first ten reds. On the additional manifest, both settings detected the same one of five reds and gave no false warnings across the ten controls. The installer candidate uses the original sampling grid.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex -->

## Compare a scene with external road geometry

The optional ETS2LA **Visualization Sockets** plugin publishes nearby road endpoints, road lengths, lane offsets and junction templates. The simulator telemetry delivered by the ETS2AP connector includes the truck's pose. It does not include those road shapes. To compare the two, use an existing compatible ETS2LA session with Visualization Sockets enabled and capture both near the same location. Record the game build, map and loaded mods separately. [Upstream plugin and endpoint](https://github.com/ETS2LA/official-plugins/blob/a05484a65451b7e8b872e5f337b630e344b105a7/Plugins/VisualizationSockets/VisualizationSockets.cs#L24-L78) · [Road format](https://github.com/ETS2LA/official-plugins/blob/a05484a65451b7e8b872e5f337b630e344b105a7/Plugins/VisualizationSockets/Classes.cs#L16-L74).

From the source checkout on Windows, use PowerShell 7.3 or later and a new output filename for each capture.

```powershell
pwsh -NoProfile -File python/tests/capture_map_stream.ps1 -OutputPath road.jsonl
python -B python/tests/sample_game_frame.py --scene scene.zip
python -B python/tests/compare_scene_road.py scene.zip --map-stream road.jsonl
```

The first command connects to the static road feed on the loopback interface. The provider resets its list of sent objects on a new connection and may resend nearby geometry to other viewers. An optional `-MessageCount` requests additional messages on that same connection. The provider sends changes when objects enter or leave its observed area, so more messages may take time to arrive. A capture contains at most 16 messages, 4 MiB per message and 16 MiB total. A capture can contain only part of the local road network. [Upstream area and update logic](https://github.com/ETS2LA/official-plugins/blob/a05484a65451b7e8b872e5f337b630e344b105a7/Plugins/VisualizationSockets/VisualizationSockets.cs#L181-L257) · [Additions and removals](https://github.com/ETS2LA/official-plugins/blob/a05484a65451b7e8b872e5f337b630e344b105a7/Plugins/VisualizationSockets/Classes.cs#L357-L405).

Read `image_lane` for the visual estimate and `map_road` for the independent road observation in simulator coordinates. A previous manual drive, if supplied, remains in `reference_track`. The static stream supplies neither a producer timestamp nor the game instance, build or mod load order. A possible geometric match cannot assign a travel lane or authorize steering.

The comparison currently projects isolated straight roads with a matching elevation and node direction. Near junction templates, overlapping decks, road endpoints or unsupported curves, it reports unknown. A heading opposite to the stored node order can occur during legal two-way travel. A lane-center result is the horizontal distance from a unique template center at the truck's position. It does not measure road banking. [Upstream lane interpolation](https://github.com/ETS2LA/ETS2LA/blob/3dfa5bd642b33181ed81a0fb7b8de7267bb3ea20/ETS2LA.Game/Data/Classes.cs#L335-L366) · [Road tangent and rotation](https://github.com/ETS2LA/TruckLib/blob/f51328b336acc134a7d29c7d8edb76c597c34416/TruckLib/ScsMap/PolylineItem.cs#L400-L405).

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex -->
