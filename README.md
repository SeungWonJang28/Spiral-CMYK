# Spiral CMYK · Python spiral art generator

Turn a photo into four variable-width spirals. Follow them from the center, inspect how their colors overlap, then export a **PNG poster, SVG pen plot, MP4 drawing video or multicolor 3MF** for Bambu Studio.

[한국어](README.ko.md) · [Start the studio](#run-locally) · [Create 3MF models](#print-a-spiral) · [Compare print times](#does-a-spiral-save-time) · [Calibrate filaments](PRINTING.md)

**[Try Spiral CMYK online](https://seungwonjang28.github.io/Spiral-CMYK/)** · [Explore ink overlap & 3D lighting](https://seungwonjang28.github.io/Spiral-CMYK/proof.html)

![Spiral CMYK renders Van Gogh with four paths and a magnified view of their shared origin](docs/cover.jpg)

## Circle or full image

**Circle** is the default. Select **Framing → Full image** to keep the entire landscape or portrait. The spiral extends to the corners and skips the sections beyond the page. Pure white and fully transparent areas are treated as blank in Full image mode.

![Full-width spiral of Hokusai with the framing control](gallery/full.jpg)

The local studio uses the same choice for 3MF. A 200 mm long edge on the bundled Hokusai produces a **200 × 134.34 mm** rectangular plate. Blank areas reveal the backing. [Printing notes](PRINTING.md)

## From a photo to editable ink layers

Choose a photo, switch off black, and export **SVG**. Each enabled ink is a separate variable-width filled path. Choose a 150, 200 or 250 mm long edge. **Measure ink** counts the 16 combinations of ink and bare paper and exports **CSV** with areas in mm². Toggle black again to see where it overlaps another color.

The browser estimates area on a 1440 px long edge with a 50% coverage threshold. SVG colors use RGB multiply blending and may vary across viewers. The Python studio models ink spread and exports separate plotter centerlines.

## Try your own photo in a browser

**Code → Download ZIP → extract → open [docs/index.html](docs/index.html)**. Double-click the file on your computer. GitHub's file viewer displays the source. No install, server or account required.

[![Watch the browser demo from photo to CMYK passes, error map and 3D lighting](gallery/tour.gif)](gallery/tour.mp4)

[Watch the walkthrough (MP4)](gallery/tour.mp4) · [Open the browser screenshot](gallery/browser.jpg)

1. **Choose your photo** or drop a JPEG, PNG or WebP. Your file stays in the browser. Choose Circle or Full image.
2. Change the turn count and stroke width. Switch K off to see the shadows change. Play **Together** or **By ink**, then save the finished PNG with a 1440 px long edge.
3. Open **Ink analysis & 3D light** for the two precomputed gallery examples. Returning to the photo page resets your session. Save your PNG first.

The quick demo samples your photo along four paths and blends variable-width ribbons. It caches the paths and draws only the new section each frame. For paper absorption, measured coverage, inverse optimization and 3MF export on your own photo, [start the Python studio](#run-locally).

## One origin, four directions

Each ink leaves the center 90° from the next. Zoom into the straw hat and the yellow marks widen. In the beard, several narrow strokes share the same space.

- **Paper** · The solver measures the area of all 16 combinations of ink and bare paper. It adjusts pen pressure and lane positions, then checks the result against the source.
- **Filament** · Four adjacent strips divide each turn. The solver trades space between colors under constraints from the nozzle, backing and surface reflection.
- **Playback** · Draw all four paths together or change the ink order. Each new pass zooms out from the center with the earlier colors still visible.

## Inspect the ink

![Interactive CMYK proof with a stroke magnifier, area fractions and CIEDE2000 color error](gallery/inspect.jpg)

1. Pin a point on the portrait. Turn **K** off in **Ink mix**. The viewer recomputes the tile color from the remaining ink combinations. Expand the 16 states to see which inks overlap.
2. Drag **Before / after** to compare initial and optimized strokes. **Proof** compares the filtered source with the simulated paper result.
3. Open **ΔE map**. Jump to **Largest gain**, then **Highest error**. On Van Gogh, one tile improves from **25.38 to 1.26**, yet the hardest remaining tile still scores **37.63**. A good mean can hide a local miss.
4. Switch to **3D light** and move the light around the same disk. Try **Apply viewing distance** and compare the eight scores.

| Reference render | Initial paper ΔE00 | Optimized paper ΔE00 | 200 mm disk ΔE00 across eight lights |
|---|---:|---:|---:|
| Van Gogh | 11.02 | **1.87** | 10.81–11.33 |
| Hokusai | 8.97 | **3.47** | 22.43–23.16 |

The demo uses compressed previews and measurements from the full-size reference renders. Re-rendering the smaller sample JPEGs can give slightly different scores. Lower mean CIEDE2000 indicates a closer color match. These are **simulations**. Paper uses a 0.55 mm Gaussian filter and a 448 px evaluation grid. The disk uses a separate viewing model at 1.6 m. Compare values within the same medium and settings.

## Run locally

Use Python 3.11–3.13 in a virtual environment. Tested with Python 3.13. MP4 export also needs FFmpeg with libx264 on your PATH.

```sh
python -m pip install -r requirements.txt
python main.py
```

The studio opens in your browser on localhost. Initial compilation may take a moment. If the browser stays closed, open the URL printed in the terminal. Stop the server with Ctrl+C after exports finish.

Drop a photo onto the canvas or put it in `img/`. The folder is created on first run. The latest image wins unless you set `IMAGE` in [settings.py](settings.py). With no input, the bundled Van Gogh opens. Circle crops the center. Full keeps the rectangular composition. The editor processes files locally. It stores exports in dated folders under `results/`.

Edit **settings.py** for persistent defaults. For unattended runs set `SHOW_WINDOW = False` and select `HEADLESS_FORMAT` from `png`, `mp4`, `svg`, `html` and `3mf`. Repeating a headless run with the same output name can replace earlier files. No flags are required.

### Make a portable proof

**Inspect draft** opens a quick analysis of the current 960 px preview. **Export → HTML** renders from the source and saves a single `proof.html` alongside the PNG set. Open it directly or send it to someone who only has a browser. It contains previews of your image and the area data. Keep private artwork private.

For an experiment, set `LANES = "fixed"` and `ALLOW_OVERPRINT = False` in [settings.py](settings.py). Compare the result with the default adaptive layout using the same source and pitch. Physical spread can still carry ink over a boundary. Change `PAPER_ABSORPTION` to explore that effect.

## Print a spiral

Choose **Circle** or **Full image**, then **Export → 3MF**. Switch between the material layout, reflected light and viewing distance. These images are simulations. Generated models contain a circular or rectangular backing and up to four color parts.

Generate a 200 or 250 mm model from either included sample with **Export → 3MF**. The compact distribution includes the calibration plate.

1. Try the [12-patch swatch plate](gallery/swatches.3mf) first. Open the 3MF in Bambu Studio as one multipart object. Keep the parts assembled.
2. Verify your printer, bed and material profiles. Match slots 1–4 to cyan, magenta, yellow and black. The sample backing also uses slot 4. Check these assignments manually if your slicer drops the hints.
3. For the examples, use a 0.4 mm nozzle, 0.20 mm initial and regular layers, Arachne walls and two wall loops. The 0.4 mm backing carries one 0.2 mm color layer. Check each layer for gaps, missing lines and unintended color changes.
4. Start at 200 mm. On the tested 256 mm A1 bed, the centered 250 mm disk leaves only 3 mm per side. Our tested prime tower used X 4, Y 220, width 30 and brim 1 mm. Check the actual tower, purge lines and bed limits in your slicer. Re-slice for your machine before printing. The models contain no printer commands.

The 0.6 mm plate may flex, warp or show the dark backing. A single color layer is especially sensitive to opacity. At the default 3.68 mm pitch the diameters give about 25.7 and 32.5 turns. Expect a graphic texture with fewer recognizable details than the PNG. All four filaments share each turn, which limits highlights and saturation.

### Relight a single print

Check **Compare 8 light directions** in the 3MF dialog or enable `FDM_LIGHT_STUDY`. The exporter freezes the chosen geometry and changes only the light azimuth in 45° steps. Open **3D light** in `proof.html` or inspect mean and 95th-percentile ΔE00 in `lighting.csv`. This lets you choose a display direction without regenerating the four ribbons. The main studio preview can redesign the plate as you change the light.

## Does a spiral save time?

We sliced twelve models with [Bambu Studio](https://github.com/bambulab/BambuStudio/wiki/Command-Line-Usage) 2.8.2.61, using Bambu Lab A1, 0.20 mm Standard, four Bambu PLA Basic profiles, textured PEI and a prime tower. Times include machine preparation. These are **slicer estimates** in hours, minutes and seconds.

| Artwork | Disk | Spiral | 3 mm mosaic | 1 mm mosaic | Spiral filament |
|---|---:|---:|---:|---:|---:|
| Van Gogh | 200 mm | **1:06:13** | 1:28:13 | 2:41:11 | 24.34 g |
| Hokusai | 200 mm | **1:05:07** | 1:30:33 | 2:47:19 | 24.31 g |
| Van Gogh | 250 mm | **1:33:36** | 2:10:47 | 4:16:50 | 37.15 g |
| Hokusai | 250 mm | **1:32:13** | 2:14:59 | 4:26:42 | 37.11 g |

**All layouts needed three filament changes.** Estimated total time fell by 59–65% against our 1 mm mosaic across these four comparisons. For the 250 mm portrait, travel alone fell from 121 minutes with the fine mosaic to about 20 minutes along the spiral. The spiral used slightly more filament in these runs. [Download all time, travel, swap and mass readings](gallery/slicing.csv).

Enable **Include 1 & 3 mm mosaics** to repeat the comparison. The mosaics use an 8×8 ordered dither of the same area weights. Adjacent cells of the same color share faces that are removed before export. Diameter, material choices and heights match. Edge coverage, spatial detail and toolpaths differ. This experiment does not establish equal-quality speedups, a benefit over ordinary 2D printing or a measured hardware runtime.

## How the colors are chosen

**Paper.** The starting directions are separated by 90°. Each channel begins at the same point. A shared spiral coordinate aligns the samples, then adaptive lanes redistribute space around a turn. A variable-radius sweep tests coverage on a fine grid. Repeated hits of the same ink count once. The feedback loop adjusts pressure and lane positions using the local color residual. The full render must lower mean ΔE00 and, with edge protection enabled, keep edge error within 3% of baseline.

The paper model accounts for the pressure curve, nib width, bleed, speed, absorption and density loss. Printer mode quantizes widths and models dot gain. Each report partitions the sampled area into up to 144 × 144 tiles. The counts for all 16 states must sum to the full raster histogram. Coverage is a numerical estimate. Pigment interactions require calibration with printed patches. Ink toggles affect the area mix view. The ΔE map always refers to the accepted full render.

**Filament.** The optical solver searches a palette of 969 feasible area mixtures per orientation sector. It checks five nearby Lab candidates with ΔE00. Flow and bead spreading change the effective visible widths. A two-way attenuation approximation accounts for the backing. Directional GGX reflection adds the highlight across the spiral. The renderer integrates light in linear RGB, applies spatial scattering and compares the result with the source at a chosen distance. It falls back to the coverage layout if the proposed plate fails to improve mean simulated ΔE00. [Model, assumptions and calibration](PRINTING.md).

## Make something else

| Use | What to take from the export |
|---|---|
| Print a poster | Lossless sRGB `spiral.png` with physical PPI. Each final export starts from the source. The default is 3072 px, raised for larger inputs up to 4096 px automatically. Thin-line sampling has a budget. Check `coverage.json` for warnings. |
| Plot a drawing | `centerlines.svg` has four numbered millimeter layers for tools such as [AxiDraw](https://axidraw.com/doc/cli_api/). It uses fixed preview strokes. Enable `SAVE_PATHS` for the sampled contact width, dry width and pressure in `paths.npz`. Pressure needs a compatible controller. |
| Teach color separation | Inspect C, M, Y, K and overlap masks, compare proof images and read the areas in mm². Try measured ink patches with `STATE_COLORS`. |
| Animate a reveal | Choose Together or By ink and export H.264. Check **Save both play modes** or set `EXPORT_BOTH`. Choose a slower encoder preset for smaller files. The MP4 is compressed. Use the PNG for print. |
| Prototype a physical edition | Compare two disk sizes or print a batch of material swatches. The model contains geometry and material assignments. The slicer decides the actual extrusion paths. |

## Rendering performance

The renderer partitions the page into four bands. It collects all five coverage maps in one pass and reuses them for 3MF generation and PNG export. Changing viewing distance reuses the current plate and reflected light.

| Local task | V3 | V4 |
|---|---:|---:|
| Van Gogh, 3072 px PNG set and 200 mm optical 3MF | 29.86 s | 9.71 s |
| Change viewing distance, server computation | 176 ms | 42 ms |
| Peak process memory during export | 1253 MiB | 1057 MiB |

Historical V3 → V4 benchmark, excluding the new HTML and lighting reports. Medians of three runs per version on an Intel Core i7-1165G7 with Python 3.13 and warmed compilation caches. Each distance test averaged five changes. Browser scheduling, slicing, printing and video encoding are excluded. PNG pixels and uncompressed 3MF contents matched the previous release for the benchmark.

## Share a result

If you found this useful, star the project and share a photo of your print in an issue. Include the diameter, nozzle, spool colors and lighting so others can reproduce the experiment. A close-up of the center and a second shot from normal viewing distance are especially useful.

## Artwork and inspiration

The original images come from The Metropolitan Museum of Art's [Open Access collection](https://www.metmuseum.org/policies/image-resources), CC0. [Vincent van Gogh, Self-Portrait with a Straw Hat, 1887](https://www.metmuseum.org/art/collection/search/436532) and [Katsushika Hokusai, Under the Wave off Kanagawa, ca. 1830–32](https://www.metmuseum.org/art/collection/search/45434).

Inspired by the variable-width monochrome spiral in [pythonSpiralArt](https://github.com/tuckershannon/pythonSpiralArt). This implementation uses four independently controlled paths.
