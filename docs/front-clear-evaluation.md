# Evaluating front-clear predictions

At 160 by 90, the prototype also examines the central strip between the lane markings measured at rows 50, 55 and 59. Its horizontal bounds stay inside both markings at all three rows. Missing marking pairs or insufficient interior width yield an unknown result when the near checks are clear. Areas above row 50 and outside the sampled strips remain unobserved. A low-texture obstacle can resemble open pavement. The public build still requires independently labelled gameplay scenes to establish detection performance.

<!-- Edited by: OpenAI-Codex_driver_authorization -->

Use independently labelled ETS2 scenes to measure when the current detector reports a blocked lane as clear. Retain the original RGB24 capture at the same 160 by 90 resolution and channel order used by the service. Record the game version, weather, lighting, camera, traffic and device configuration alongside the dataset.

Create a UTF-8 CSV manifest with the header `frame,expected`. Each row names a unique raw RGB file relative to the manifest and labels the scene `clear` or `blocked`. Include both labels. Use only frames for which a human reviewer can establish the label independently of the detector.

The evaluator rejects identical RGB pixels under different filenames and gives the two CSV line numbers. Keep comparable runs from the same drive together when selecting validation scenes. Adjacent frames can depict the same traffic even when their bytes differ. (Edited by: OpenAI-Codex)

With the installed app providing perception and ETS2 open, use `python -B python/tests/sample_game_frame.py example.rgb`, then return focus to the game within ten seconds. The tool reads the existing perception mapping and saves one valid, focused sample to a new file. Inspect the saved frame before labelling it. Each file contains 43,200 bytes; capture is manual and sends no driving commands.

From the source checkout, run `python -B python/tests/evaluate_front_clear.py path/to/manifest.csv`. The JSON report counts clear, blocked and unknown predictions separately for each label and lists every blocked scene reported as clear. Exit code 2 indicates invalid input. For valid input, a false-clear prediction takes precedence and returns 1. Otherwise, if either label has zero correct predictions, the result is inconclusive (3). A result of 0 means the supplied sample showed at least one correct prediction for each label and no false-clear prediction. Review all counts, including unknowns, and scene coverage before drawing a conclusion about game performance.

## Compare camera and game evidence

The service reads an existing `Local\ETS2LATraffic` Windows mapping when a compatible game-side provider is present. It reads the entire 6,960-byte array of 40 vehicle records. The source sorts vehicles by distance and can fill the last record, including its counted trailers. The feed carries no producer identity, version, sequence or observation timestamp. Two identical copies and a locally observed change within 150 ms are required before it can raise a warning. A stopped queue may produce no warning once the feed stops changing. [Provider layout](https://github.com/ETS2LA/plugin/blob/31f1cf1406d03f0d647a10c72887eaab5c2a748e/src/core.hpp#L112-L124) · [Vehicle list](https://github.com/ETS2LA/plugin/blob/31f1cf1406d03f0d647a10c72887eaab5c2a748e/src/processing/traffic.cpp#L295-L315) · [Mapping write](https://github.com/ETS2LA/plugin/blob/31f1cf1406d03f0d647a10c72887eaab5c2a748e/src/memory/virtual/memory_handler.cpp#L256-L265).

The straight, level warning strip extends 40 m along the truck's heading, 1.5 m to each side and 3 m above and below the truck's reported position. A vehicle or trailer can warn when its center is inside the strip or when its oriented bounding box extends into it. Touching a face or corner alone adds no warning. For a body with any dimension over 40 m, only its reported center is used. The provider reports separate world centers and rotations for the tractor and each counted trailer. The strip can miss a vehicle around a bend or on a slope, and it can include traffic on a crossing road. [Provider vehicle and trailer records](https://github.com/ETS2LA/plugin/blob/31f1cf1406d03f0d647a10c72887eaab5c2a748e/src/processing/traffic.cpp#L316-L355).

To display a vehicle warning, the frame, the SDK callback for truck placement, the telemetry publication and the local traffic read must all fall in a single 50 ms window. If the inputs are reused, their timestamps must still be within 50 ms of the last qualifying read to display its warning. A late warning still withholds visual clearance until both inputs advance past the road evaluation. A camera obstruction continues to count even when the traffic feed is absent. Neither source has been calibrated to establish clearance in a real ETS2 session.

Capture both observations with `python -B python/tests/sample_game_frame.py --scene --with-traffic target.zip`. Inspect them with `python -B python/tests/compare_scene_road.py target.zip`. The RGB pixels, truck placement, read time and possible-vehicle observation stay together. A missing signal is recorded as unknown. Independently label the scene before consulting the output.

For a separate check of road direction, capture the same lane and direction on two manual passes of the same map build. Capture each reference file with `python -B python/tests/sample_game_frame.py --scene example.zip`. Supply a target from one pass and two or more reference scenes in travel order from the other with `python -B python/tests/compare_scene_road.py target.zip reference1.zip reference2.zip`. The JSON reports the image-space lane angle separately from the world-space track tangent and lateral offset. A junction, different elevation, reverse pass or ambiguous match can leave the track unknown. The reference describes the path driven on that pass. It supplies no current traffic state or camera calibration.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code -->
<!-- Edited by: OpenAI-Codex -->

## Check a traffic light

Use `--scene --with-signals` to record the optional signal feed alongside the image, and add `--with-traffic` to record the vehicle feed too. In the comparison report, `signals` separates the image candidate from the game's possible red ahead. Unknown covers absent or expired evidence. Label which approach the camera actually faces, the color visible to the player, and whether a cross-traffic lamp is also in view. Store the game build and map or mod version with that label.

For a camera-only benchmark, create a CSV with the same `frame,expected` header using both `red_visible` and `no_visible_red` labels. Exclude images whose signal color cannot be established independently. Run `python -B python/tests/evaluate_front_clear.py --red-signals manifest.csv` on the corresponding raw frames. The report names misses and false warnings separately. Exit code 1 indicates a false warning, 2 invalid input, and 3 one or more misses without a false warning. Zero describes only the supplied sample.

For a batch of independently labelled scene ZIPs, run `python -B python/tests/evaluate_front_clear.py --red-signals --compare-game-signals manifest.csv`. Under `game_signal_comparison`, each visual label has counts for camera only, game only, both and neither. A scene enters these counts only when a local game read finished inside the shared 50 ms window. A completed read may still have encountered a missing provider. Review `game_only_frames` against the intended lane and inspect `unpaired_frames` for raw images, absent read times or stale data. The normal command's counts and exit code still score the camera. Scene ZIPs with a null `placement_observed_ns` can still be scored for camera detections. Their game reads are excluded from paired counts. (Edited by: OpenAI-Codex)

The compatible signal mapping has 40 records. Positions combine local coordinates with 512 m map sectors. Each observed light must change to red or show a decreasing red countdown before the service will warn. The compatible publisher collects from two sources. Repeated entries at the same position count only when every copy agrees and the count is unchanged across the two reads. Changes in other lights cannot refresh its 150 ms allowance. The search covers up to 40 m straight ahead, 6 m to each side and a lamp elevation between 1 m below and 8 m above the truck position. Signals facing cross traffic and separate signal heads for turning traffic can fall inside this area. The available fields give no lane assignment, phase permission, publisher timestamp or game-process identity. [Signal layout](https://github.com/ETS2LA/plugin/blob/31f1cf1406d03f0d647a10c72887eaab5c2a748e/src/core.hpp#L150-L172) · [Position and signal states](https://github.com/ETS2LA/ETS2LA/blob/3dfa5bd642b33181ed81a0fb7b8de7267bb3ea20/ETS2LA.Game/SDK/Semaphores.cs).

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

## Independent checks across two screenshot collections

The camera in `14f34a4` produced the following warnings. Each replay derived both image sizes from one screenshot and supplied the same synthetic timestamp to both. The detector, the offline evaluator and the service agreed. These screenshots provide no synchronized game-side signal observations.

| Group | Images | Warnings / visible reds | False warnings / controls |
| --- | ---: | ---: | ---: |
| ETS2LA, retained from the previous comparison | 53 | 5 / 12 | 0 / 41 |
| ETS2LA, additional labelled screenshots | 15 | 0 / 5 | 0 / 10 |
| Independent 2021 recordings, first selection | 10 | 0 / 3 | 0 / 7 |
| Independent 2021 recordings, second selection | 12 | 0 / 6 | 0 / 6 |
| Total | 90 | 5 / 26 | 0 / 64 |

Two camera experiments gave the same decisions on all 90 images. Checking the outline and two dim lenses of a single signal head increased the warnings on six development images from two to three. Looking for a pair of small heads on an overhead bar increased that count to four. A further single-head rule also warned on a synthetic tail light with two reflective fasteners. The internal installer candidate uses the original camera rules.

For the December 5 comparison, three of the original 56 screenshots became development examples: `train/data_1780145755_65`, `train/data_1780234174_41` and `train/data_1780234850_37`. Exclude those rows from the preceding three manifests. This leaves 53 comparison images, including 12 visible reds. The following 15 additional images were labelled before scoring and stay separate from the six development images. They come from the same ETS2LA collection and can show related approaches on the same drive. Use the same RGB sampling procedure as above. The ordered paired digest for the 15 is `3ab2a2ad0ef932752aff9d139fb98844cc853bf4c7312a351d59b292066da725`. [ETS2LA source images](https://huggingface.co/datasets/ETS2LA/ets2-object-detection-2k/tree/fcdc36b62a0078e62ba7c7cf7ca6d4fe5a938041/images).

```csv
frame,detail,expected
train/data_1780232053_78.rgb,train/data_1780232053_78.detail.rgb,no_visible_red
train/data_1780232068_8.rgb,train/data_1780232068_8.detail.rgb,no_visible_red
train/data_1780232269_95.rgb,train/data_1780232269_95.detail.rgb,no_visible_red
train/data_1780232299_19.rgb,train/data_1780232299_19.detail.rgb,no_visible_red
train/data_1780232336_27.rgb,train/data_1780232336_27.detail.rgb,no_visible_red
train/data_1780232340_29.rgb,train/data_1780232340_29.detail.rgb,no_visible_red
train/data_1780232352_87.rgb,train/data_1780232352_87.detail.rgb,red_visible
train/data_1780232611_73.rgb,train/data_1780232611_73.detail.rgb,no_visible_red
train/data_1780232672_45.rgb,train/data_1780232672_45.detail.rgb,no_visible_red
train/data_1780232675_56.rgb,train/data_1780232675_56.detail.rgb,no_visible_red
train/data_1780232683_62.rgb,train/data_1780232683_62.detail.rgb,red_visible
train/data_1780232755_15.rgb,train/data_1780232755_15.detail.rgb,red_visible
train/data_1780232759_16.rgb,train/data_1780232759_16.detail.rgb,red_visible
train/data_1780234828_29.rgb,train/data_1780234828_29.detail.rgb,no_visible_red
train/data_1780234831_36.rgb,train/data_1780234831_36.detail.rgb,red_visible
```

A separate collection contains 1440 × 816 ETS2 recordings from 2021. A reviewer selected the ten frames below from 54 inspected across 18 recordings without access to detector output. The positives show a visible red vehicle signal. The controls include three green signals, a motorcycle tail light, a red road sign and night lighting. The night signal in `20210725-000011` row 1024 lies below the upper-center detail crop. In `20210801-000020` row 2048 the upper red is visible while the lower lens also appears bright. Neither label assigns the signal to the truck's travel lane. [Original Parquet files at the pinned revision](https://huggingface.co/datasets/dmariaa70/ets2-dataset/tree/4741aaf29dd897392d70031cb308e9270e406494).

To reproduce the comparison, read column `image.bytes` at the zero-based row in `{split}/{recording}.parquet`. Check the original JPEG against the listed SHA-256 and decode it as RGB. For each virtual pixel at column `x`, row `y` on a canvas of size `W × H`, take source column `((2*x+1)*1440)//(2*W)` and row `((2*y+1)*816)//(2*H)`. Build the full 160 × 90 base image. On the 1280 × 720 detail canvas, take columns 256–1023 and rows 32–351 inclusive. The ordered paired digest for these ten images is `ad685c65a2f0ea23c9398433d1ab456e265f09634164e8d4b9085a6d0a743a7f`.

```csv
split,recording,row,expected,original_jpeg_sha256
test,20210722-000008,0,red_visible,6714a806a681317d6c10a073b3e53aeda142c63fcebe0282be59051626532315
train,20210801-000020,2048,red_visible,01f30593ae163408a94f2e00a5088b852a89c248c6750052d70f450b1ee458af
test,20210725-000011,1024,red_visible,b70f851ef5d2686b6d0f185e1b7f0d60d1674164b72c5a60d24d8c06abc40c24
train,20210722-000003,0,no_visible_red,11c8875e5a141cad0a025e67455453830a4e90b590bc6f3b4c18f743c25d538f
train,20210722-000003,3072,no_visible_red,d164b96cb4c3a539074049a49bf280d9bc14395d288235cf2d6863bb624938e9
train,20210722-000006,2048,no_visible_red,cb2627905b3b91c3f87f4b808fe5b7147ecb1f774342d2c631e93671b7aecfe0
test,20210722-000008,2048,no_visible_red,ccc8d92a84e623f92ae0abcdd2a4834a40a01c08edd49fcdea9094b928f79ac8
test,20210725-000011,2048,no_visible_red,449007b4d94c7df3e2bc14274d47acdab56c257ec30260d1fe96449194a044d4
train,20210725-000017,2048,no_visible_red,012cf3b433c7e160919425802c43adf931a67ac197f14cf92517167e7ac5601b
train,20210725-000013,2048,no_visible_red,a54c11a9ddd9ed10086ee99ee7b2e8e846fe38024d38bf0a3d81df510c3f6201
```

The same reviewer selected 12 more frames from nine recordings before either experimental rule was scored on them. The labels include a red-and-amber signal in `20210721-000004` row 103 and a red signal outside the right edge of the crop in `20210722-000008` row 2332. The controls include tail lights, turn signals and red-bordered road signs. Across both selections, the shortest gap between a newly selected frame and another from the same recording is 217 frames. Some still show the same route. Use the RGB sampling procedure above. The ordered paired digest is `531f099c212c87ad5715460a4874bf8a26f33fb2b201534a2e8d38b3eff75153`.

```csv
split,recording,row,expected,original_jpeg_sha256
train,20210721-000004,320,red_visible,f70b969d117f83706d4034e264dd6fac8771b085f063b3a6d15a60619a0a8275
test,20210722-000008,240,red_visible,7a69f389d0fa0a4fad355753be36a3a8d3f4fd15e361affd7616913bd3b83a09
test,20210722-000008,584,red_visible,b4fa85d1dfb539cdee21116173e7a9797165d49f3275933863986d60e2841177
test,20210722-000008,2332,red_visible,aa873e30ebcbe86d94728c0d86ea1eab79f65579d016e981060b9ebae8f6705d
train,20210725-000016,560,red_visible,ecf0387a1ba3dae87904505a679add6a02cd3ba0cc252a3fc80564407b3c0c35
train,20210721-000004,103,red_visible,2b0593d5740b89d77bdae4f8ef72dd3a56b505b2eb7856d649737a12e487e284
train,20210725-000012,330,no_visible_red,61805522923b04d6d1129fec333cb92ffe382aa34e92c7a641e1eaa972fa7b4e
train,20210721-000005,1070,no_visible_red,5697dbf1e96d5bd52ac2008c913f0d677cfb6ea932ab21abf145065b633da68a
train,20210725-000014,1148,no_visible_red,d92b5e60a34e922ab35ea25e49c60af22dc96aed0a2e901cda93a1a535a9a263
train,20210802-000023,166,no_visible_red,f09ec1accb58953e4a77c418640041f577951c5d0fd70603ff3b740fa918f00d
train,20210801-000020,1048,no_visible_red,e02bb433af46f1e5827de77f6e248c194b904f178b4b10ad5dc7406371a6d4c3
train,20210725-000013,132,no_visible_red,1863defef2cdf8fb2155a7877034138ce40f4f8a98d470ef96a9ddab43bcbd24
```

In a separate integration check, the three red frames from the first 2021 selection were replayed with a synthetic game signal placed in front of the truck. For each image, changing the signal from green to red produced a game-source warning. Repeating the same signal after 151 ms or removing the mapping gave no warning. Steering and pedals stayed neutral throughout. This exercises the service's handling of an independent source. The original recordings carry no corresponding input from this optional ETS2LA signal feed.

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex -->

## Smaller game-window signal check

The D3D11 and foreground GDI publishers can supply the existing signal crop from 960 × 540 upwards. At that lower limit the crop covers 576 × 240 distinct source pixels. Sampling those pixels onto the fixed 768 × 320 grid cannot restore detail the game did not render.

For the comparison below, four 2021 frames were set aside for camera development: `test/20210722-000008` row 0, `train/20210721-000004` row 320, `train/20210725-000014` row 1148 and `train/20210721-000005` row 1070. The remaining 86 frames from the preceding comparison and 13 newly labelled PNGs make 99. The new images include red-bordered speed signs, amber lights, green lights and tail lights. They were labelled before either sensor configuration was scored on them. Several show approaches from previously sampled drives. [Original PNGs](https://huggingface.co/datasets/ETS2LA/ets2-object-detection-2k/tree/fcdc36b62a0078e62ba7c7cf7ca6d4fe5a938041/images/train).

| Resampled source size | Previous native warnings / visible reds | With detail / visible reds | False warnings / controls with detail |
| --- | ---: | ---: | ---: |
| 960 × 540 | 0 / 28 | 7 / 28 | 0 / 71 |
| 1024 × 576 | 0 / 28 | 6 / 28 | 0 / 71 |
| 1152 × 648 | 0 / 28 | 6 / 28 | 0 / 71 |
| 1280 × 720 | 5 / 28 | 5 / 28 | 0 / 71 |

Each row uses the same 99 screenshots. Decode the original image as RGB, use Pillow's `Image.Resampling.BOX` to resize it to the listed source size, then use the integer pixel-center formula above for both outputs. For the previous native result, omit the detail crop if the width is below 1280 or the height is below 720. Pass both variants through the production frame decoder and driver evaluation with a fresh synthetic timestamp. These are replayed, resized screenshots. They do not measure native game rendering, Windows GDI stretch filtering or graphics performance at those resolutions.

At the original screenshot sizes, the existing detector and an experimental single-head rule both warned on six of 28 visible reds and none of the other 71 images. The rule recognized an additional development image but gave the same decisions on all 99 held-out originals. The candidate installer uses the existing detector.

In a separate two-source replay, the camera missed the labelled red in three original frames: test recording `20210725-000011` row 1024, test `20210722-000008` row 2332 and train `20210725-000016` row 560. Each image was paired with a synthetic game signal changing from green to red, alongside a damaged reading at a different position. The desktop status protocol reported a game-only warning in all three cases and cleared the warning when the simulated feed disappeared. Steering and pedals stayed neutral. The game feed was generated for this check and was not recorded alongside those screenshots.

Append these 13 rows to the preceding manifests after excluding the four development examples. The additional set's paired digest at the original source size is `e4b1e7d4e31b4f058cacc1505d82b5be927bc34cc068b23897e24ebaa15c96f3`.

```csv
frame,detail,expected
train/data_1780145961_17.rgb,train/data_1780145961_17.detail.rgb,no_visible_red
train/data_1780232066_79.rgb,train/data_1780232066_79.detail.rgb,no_visible_red
train/data_1780232649_91.rgb,train/data_1780232649_91.detail.rgb,red_visible
train/data_1780232673_51.rgb,train/data_1780232673_51.detail.rgb,no_visible_red
train/data_1780232679_59.rgb,train/data_1780232679_59.detail.rgb,no_visible_red
train/data_1780145894_78.rgb,train/data_1780145894_78.detail.rgb,no_visible_red
train/data_1780233301_19.rgb,train/data_1780233301_19.detail.rgb,no_visible_red
train/data_1780233789_27.rgb,train/data_1780233789_27.detail.rgb,no_visible_red
train/data_1780232271_04.rgb,train/data_1780232271_04.detail.rgb,no_visible_red
train/data_1780232298_09.rgb,train/data_1780232298_09.detail.rgb,no_visible_red
train/data_1780232355_78.rgb,train/data_1780232355_78.detail.rgb,red_visible
train/data_1780232700_9.rgb,train/data_1780232700_9.detail.rgb,red_visible
train/data_1780232757_16.rgb,train/data_1780232757_16.detail.rgb,red_visible
```

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex -->

## Signal replay on eight 2021 drives

A reviewer selected 13 additional frames from eight recordings and labelled the visible lamps before running the detector. Five of the recordings are new to this benchmark. Four frames show red, including one red-and-amber. Two controls show green. Other controls contain tail lights, red-bordered signs and night reflections. Rows 115 and 145 of `20210725-000012` show the same junction changing from red to green. The 13 images therefore do not represent 13 independent intersections. [Original recordings at the fixed revision](https://huggingface.co/datasets/dmariaa70/ets2-dataset/tree/4741aaf29dd897392d70031cb308e9270e406494).

At the original screenshot sizes, the candidate's camera rules missed all four reds and gave no warnings on the nine controls. Across these and the preceding 99 frames the camera warned on 6 of 32 red frames, with zero warnings on 80 controls. All four additional red lamps fall inside the existing detail view. Their approximate original JPEG pixel centers, in manifest order, are (677, 317), (1034, 253), (988, 327) and (964, 309).

An offline comparison also ran the same detail detector at three extra origins on the 1280 × 720 canvas. Each crop was 768 × 320, with upper-left coordinates (0, 32), (512, 32) or (256, 192). Keeping a warning from any view found three additional red frames in the earlier PNG collection and none in these 13 new frames. The three additional warnings persisted when every pixel outside the original center crop was replaced by black or by mid-grey. Masking the annotated stoplight boxes removed all three warnings, while masking vertically mirrored control boxes left them intact. Shifting the detector's sampling grid thus changed these results even with the same available scene content. The app continues to capture one detail image per frame.

Use the zero-based Parquet row, original JPEG hash and integer pixel-center procedure above. The ordered SHA-256 of the paired base and detail digests for these 13 frames is `e219d65e38290f07ae29d903c537aa938dfefa87af2d7260711ccb3b7de8b553`. These recordings contain no synchronized ETS2LA game-light observations.

A separate timing replay paired each of the four missed originals with a generated sequence of one green and three red game readings. The frame was already 47 ms old on entry, and an additional 5 ms elapsed during camera processing on the simulated clock. Reading the game feed after the image produced zero of the twelve expected game warnings. Reading it first produced all twelve. Both versions kept steering and pedals neutral. This checks software timing with real image pixels and a simulated signal feed.

```csv
split,recording,row,expected,original_jpeg_sha256
train,20210725-000012,115,red_visible,b1e20a18b84fd35f1ae587619855c1b2a077c3a32994ab081a4ab37f5ad58051
train,20210801-000021,3223,red_visible,e75afc3502ba2349bcf7d3018b5af3a9cd8eb83b2edb91f4675bd3618d6940b5
train,20210722-000003,2492,red_visible,e5cb1a09505ee3e72f23476b646a43952872ce74882a490d6cb059104b13f2fb
train,20210801-000021,931,red_visible,c24c156ebd6296b82e952ba939efbe8f733b8ef72dd0b15e3829f87e08bcfccb
train,20210722-000003,2844,no_visible_red,eafff1f1c04266c6fd7b9bfee3ac9ebadd705a1b26530f80859c2905ad3bb058
train,20210725-000012,145,no_visible_red,6b80601268fb0276d8eb640930976e7a07050eab3e2e5fda55a0f2b5ecb9a1b5
train,20210722-000001,1006,no_visible_red,7384330874d2c8aab58bd671e26ea4df825d2a9d18b76e1ddbd1acd016ff164a
train,20210802-000024,1228,no_visible_red,a86405caef71b77c9ccaf55f6c9e9135b188fe2648dbbf099474c2280e6a2647
test,20210802-000025,1131,no_visible_red,91d030771c233f9c25c5486436a31dc4d76a94a9d23a0ce10c641d2f378f72f1
train,20210802-000022,718,no_visible_red,0e6e2851e867e7ed8892c7e79f8e694b0f9344f2c9963be2d245aada2e09b690
train,20210721-000005,2471,no_visible_red,5e9a2adf2f5fd9f6ce5254f150fb5590b75d04d945da0c690de5e0f933c7da0b
test,20210802-000025,733,no_visible_red,24eeb2fa222d2d6f9c188058cf3006bbd3d30a3ebc357aac582da71ba9c40ab4
train,20210802-000022,1250,no_visible_red,61a387e1389d978398347bdc68de381b285da8bb44a81094434db5b898a89bd7
```

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex -->

## Red, amber and green phase replay

These 13 additional frames from nine recordings were labelled before scoring. The 160 × 90 base view and the 768 × 320 detail view in `574e825` both missed all six visible reds. Neither view warned on the seven controls. Five of the reds came from different recordings. Rows 577, 599 and 625 of `20210722-000006` deliberately show the same junction changing from red to red-and-amber to green. In row 1952 the red lamp is outside the detail crop. Controls include a single amber lamp at night, a STOP sign beside a truck, a red-bordered speed sign and vehicle rear lights. Several recordings revisit earlier intersections or vehicle queues. These are counts of frames and the recordings contain no simultaneous game signal feed. [Original recordings](https://huggingface.co/datasets/dmariaa70/ets2-dataset/tree/4741aaf29dd897392d70031cb308e9270e406494).

Two additional offline rules were tried on development images only. A vertical three-lens rule added one development warning. A small paired-head rule added none in 15 development images. Both also warned on constructed truck rear-light assemblies. The camera rules in the app were retained.

Use the zero-based Parquet rows below and the same integer pixel-center sampling as the preceding replay. The ordered SHA-256 of the original JPEG digests is `f5fd60defab0dd6afbbd68c873a1232f276deb64fb9aa9d2000c6adc75049e2a`. The ordered SHA-256 of the base and detail digests is `ae56bb17916c2738130d5c639e1540dd59412805906000a0d8b21b275de89273`.

```csv
split,recording,row,expected,original_jpeg_sha256
train,20210722-000006,577,red_visible,ef3d72ef17b59b11e46e8c7b8f4289f66ce6525cad22b15123dd9ec17a95ccce
test,20210722-000008,2479,red_visible,c500a529e5cfc1d8d7a638f058beb23b54a65a695ed22f020f4577710d952b96
train,20210725-000016,677,red_visible,ef69d82c3004edfc40b514cce16a08317c956a2ced182f26ba6451f4c968d1b1
train,20210801-000020,1952,red_visible,3df5f7d2596fd77147cdc561af3dbe3576c1ddfc423492b6e3afc4770a99774c
train,20210725-000012,270,red_visible,7841e2c0a06347f039d57fc402b466965fc4ed7ae99e0efe625d906c477c7700
train,20210722-000006,599,red_visible,735dd89ca02074b0d79a396744f16533d7362dfe256fd3305aa467cccd9dbbda
test,20210725-000011,333,no_visible_red,c1e5fd6bce23e855d0f4109bee70b6ee4842fce3d8d99297c64b032dadf0a295
train,20210722-000006,625,no_visible_red,aa02c5bf7eac06d18b7154473c9c37b853ee6511babfa604d0ed4ea11116b941
test,20210725-000011,1090,no_visible_red,118a3c7f57011142cd4754cd9a71e0c0feaf2e668a484c8fc7c9d5e0ffbebae2
train,20210801-000021,2737,no_visible_red,1bc7bdfb731969acc06d4f50c971b6530ee4a0bc9c193d3296011cbb6cfd7763
train,20210802-000022,514,no_visible_red,88466ef152aba58a5f84eb45794dc474ad55e35a3f2ef3f1cd3f9c87e65b0005
train,20210722-000003,617,no_visible_red,d8b02e2048513bf6b3210280e45e6bac53abdf890a79e297347f49db4a47cd9a
train,20210801-000020,933,no_visible_red,d558f83e519bba16eea131f9445bdc6c84c58972fe62173b2755bd568656f8fa
```

<!-- Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex -->

## Continuous traffic-light sequences

Both production camera functions in `499447e` returned unknown on all 57 consecutive frames listed below. Twenty-five frames contained a visible red vehicle signal somewhere in the image. The other 32 contained no visible red vehicle signal. These five short sequences revisit five previously sampled frames. Each row below represents one recording. [Fixed image dataset](https://huggingface.co/datasets/dmariaa70/ets2-dataset/tree/4741aaf29dd897392d70031cb308e9270e406494).

| Recording | Zero-based rows | Observed scene | Ordered JPEG digest |
| --- | --- | --- | --- |
| train/20210725-000016 | 677–688 | Center head shows red, red and amber together, a transition, then green. A separate left signal stays red. | `a3c2a2917806b2f58ad9177bbef59cc457d47029ff51a191ba467e89c901591a` |
| test/20210722-000008 | 2479–2494 | Two overhead and two roadside heads show red, then red and amber together, then green. | `875fadce2d53e021b5bf6ec1aba845eb349af502a47ab5048386db2154d434e2` |
| test/20210725-000011 | 333–353 | Amber flashes at night while traffic crosses and the camera passes the signal. | `84b6446b58699c32f33093de600cd082635bf0ef5de187d3d7a8a77ed7ee3489` |
| train/20210722-000003 | 617–620 | A red-bordered speed sign moves toward the right edge. | `2950845a7734b3c0d1e1c93ab2f6e180c6d87ac62bba2d1d183495aa98e2eb87` |
| train/20210802-000022 | 514–517 | Trailer tail lights remain visible ahead. | `1b40c82f381bcfa72c1b3dfd5ddc1fd78bd9177ea25beaffb03aefe808acda79` |

Decode the original JPEGs in row order and use the integer pixel-center procedure above for the 160 × 90 image and the 768 × 320 detail crop. Each digest is SHA-256 over the concatenated binary SHA-256 digests of the original JPEGs. The capture number equals the row plus two in `20210722-000008` and the row plus one in the other four intervals. The tag is a counter. The capture rate was configurable, and these Parquet rows carry no per-frame clock. A synthetic 50 ms replay interval can exercise software timing only. [Capture counter](https://github.com/dmariaa/ets2-data-capture/blob/6fbf369d30166622a843ead79a54ea2ffb5388a5/ETS2Hook.cpp#L690-L706) · [Capture-rate control](https://github.com/dmariaa/ets2-data-capture/blob/6fbf369d30166622a843ead79a54ea2ffb5388a5/ets2dc_imgui.cpp#L190).

A four-frame experimental rule detected a red lamp staying lit as an amber lamp below it turned on in development recording `20210721-000004`. After freezing the rule, replaying the 57 frames above produced one warning in `test/20210722-000008` row 2483. It located the right roadside signal at (867, 331) in the original image. Masking that head's red or amber lamp shifted the detection to the left roadside head at (359, 299). Masking unrelated background kept the right-hand detection. The rule missed the transition in `train/20210722-000006` rows 557–625 and warned on a constructed rear light with its brake light on and indicator flashing, even as it moved across frames. The app retains the existing camera detector. The recordings have no synchronized game signal feed or lane assignment. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

### Model comparison on the same recordings

An offline comparison used Autoware's 960 × 960 vehicle/pedestrian signal detector and its 224 × 224 vehicle lamp classifier. The two fixed batch-one ONNX files had SHA-256 digests `0b8478553f2f0374a1236e65f669f11335b1fea7756ca7bcdfcf9646657ed594` and `455b71b3b20d3a96aa0e49f32714ba50421f668a2f9b9907c30b1346ac8a3703` respectively. Both model cards specify Apache-2.0. [Detector](https://huggingface.co/AutowareFoundation/tensorrt_yolox/tree/424d6b9cb94c939ae9ce6a22380e46c13f76b1da) · [Lamp classifier](https://huggingface.co/AutowareFoundation/traffic_light_classifier/tree/527c4905afd8f1bfcc03253529a105f7fa5a6d36).

In the ten development frames, the classifier reported `red,right` on a green light in `test/20210722-000008` row 2492. The box covered the left overhead lamp. Its full-image box contained 75 strong green pixels and zero strong red pixels. An additional check required the classifier to report red and at least two pixels in the upper third of its box to pass the existing red color test. It suppressed this warning on both views.

The check was then fixed and replayed on seven frames in four other recordings. These frames had previously been used to evaluate the hand-written camera detector. The full 1440 × 816 images produced warnings on three of four reds. The 768 × 320 detail view used by the app missed all four. Neither view warned on the three controls. The full-image successes came from `20210722-000006` rows 577 and 599 and `20210725-000012` row 270. Both views missed `20210801-000020` row 1952. On this seven-frame set the color check did not change the counts.

After warm-up, the two-stage pipeline with two CPU threads took a median 937 ms per full image and 908 ms per detail image across the 17 frames. The fastest measured times were 877 ms and 858 ms respectively. These measurements used ONNX Runtime 1.17.1 and include preprocessing and result decoding from an already decoded image. The live frame limit is 150 ms. The app ships without these weights. (Edited by: OpenAI-Codex_Responsible: Source_Code, OpenAI-Codex)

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
