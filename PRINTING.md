# From a spool to a visible color

[Studio and downloads](README.md) · [한국어 보정 방법](README.ko.md)

Try the [swatch plate](gallery/swatches.3mf) before committing to a large disk. It uses a 62 × 47 mm backing and twelve 12 mm squares. Our A1 slice estimated 29 min 27 s and 6.24 g. The backing and black squares share a filament.

## Rectangular plates

Select **Full image** before exporting. Set `FRAME = "full"` for unattended runs. `FDM_DIAMETER` sets the longer side in millimeters. Read the actual width and height from `size_mm` in `relief.json`. The default `"circle"` keeps the disk workflow. Install the updated requirements for Shapely 2.1 or later.

![Portrait plate preview in the studio](gallery/full-print.jpg)

The plate keeps its continuous backing. The color layer stops at the four borders and leaves the backing exposed on pure white areas after nozzle-scale downsampling. Transparent pixels are composited over white. The default backing is black. Small details and narrow clipped ribbon tips can disappear during slicing. Check each layer. A rectangle occupies the bed corners differently from a disk. Check the prime tower and purge areas before printing. The disk timing table applies only to circular prints.

## Measure your material

1. Use the same spool, slicer profile, backing, layer height, cooling, speed and surface pattern that you intend to use on the disk. The generated swatches follow the selected backing and assumed layer height.
2. Look down on the plate with positive Y at the top. The columns run **C · M · Y · K** left to right. The row nearest the front has one color layer, the middle has two and the back has three. For the bundled 0.20 mm profile these are 0.20, 0.40 and 0.60 mm on a 0.40 mm black base.
3. Record one diffuse sRGB value per patch under consistent neutral lighting. Prefer a colorimeter with a documented conversion to sRGB. With a camera, lock exposure and white balance, include a neutral reference, avoid glare and sample the center of each square. A photograph is an approximation. Repeat at another angle to check how much gloss changes the reading.
4. Put the values in `FDM_SWATCHES` in [settings.py](settings.py). Each key is a tuple of backing index, backing thickness and color thickness in mm. The four entries are sRGB hex values in CMYK order. There is a syntax example in the settings file. Restart the studio. Check `optics.measured_stack` in `relief.json`. An exact match replaces the diffuse stack estimate. Other thicknesses use the model. Keep a separate calibration for each spool set and process.
5. Compare the result with an independently printed sample. Set `FDM_FLOW` from measured relative extrusion and `FDM_SPREAD_MM` from the residual **one-sided** width error after flow correction. Use separate single-line coupons for width. Solid swatches alone cannot identify the spread, refractive index or roughness.

## What is simulated

* **Physical footprint.** The minimum radial allocation is 1.15 nozzle diameters. Four ribbons partition a turn. A rounded bead cross-section approximates how flow changes apparent width. The model adds both edge spreads and normalizes the resulting widths to the pitch. This is a lateral coverage estimate. Actual tracks depend on the slicer. Check narrow bends in the sliced preview.
* **Substrate.** Each layer blends its thick-sample diffuse color with the layer underneath. The backing first blends with the support surface. Remaining substrate weight is approximated by `exp(-μ h (1/cos θᵢ + 1/cos θᵥ))` with internal angles from Snell's law. The effective per-filament attenuation μ is measured in inverse mm. It is an adjustable RGB approximation using a scalar per material.
* **Reflection.** A GGX microfacet distribution with direction-dependent roughness, Smith masking and Schlick Fresnel adds specular reflection to diffuse and ambient terms. The local circumferential direction approximates bead alignment. Tilt angles start at the surface normal. Azimuth runs counterclockwise from the right. Changing eye angle changes radiance in a top-down map. The preview keeps the plate circular.
* **Perception.** The renderer blurs linear light for local scattering and integrates it over a 320 px viewing grid. It filters both reference and simulation with the same Gaussian whose physical sigma is viewing distance times the tangent of angular sigma. At 1600 mm and 2 arcminutes this is about 0.93 mm. Metrics use D65 sRGB Lab and the circular area.
* **Selection.** A coarse preview uses fewer samples. The export partitions the remaining lane budget in sixteenths, searches 64 orientation sectors, smooths the assigned widths, then compares two complete 1800 px simulations. The coverage-only geometry remains available via `FDM_OPTICAL = False`.

| Simulated mean ΔE00 | Coverage layout | Optical layout |
|---|---:|---:|
| Van Gogh 200 mm | 17.11 | 10.81 |
| Van Gogh 250 mm | 16.85 | 10.52 |
| Hokusai 200 mm | 27.37 | 22.43 |
| Hokusai 250 mm | 27.25 | 22.33 |

The two layouts were evaluated under the same assumed conditions. The defaults are illustrative PLA-like values. No physical sample has been measured. Large residuals remain, especially in pale areas of the wave. Four always-present colors and a dark backing limit the available gamut. The model omits spectral scattering, true refraction through individual beads, detailed shadows, thermal deformation and the actual slicer's seam and infill directions. The optimizer searches a finite set and does not guarantee the best possible print.

## Read an export

| File | Meaning |
|---|---|
| `spiral.3mf` | Multipart plate with filament assignments and Bambu Studio hints |
| `layout.png` | Nominal material boundaries in the mesh |
| `relief.png` | Simulated reflected light including estimated bead coverage |
| `perceived.png` | Filtered circular artwork at the selected viewing distance |
| `relief.json` | Geometry, optical assumptions, selected solution, area fractions and color errors |
| `swatches.3mf` | Calibration plate for the chosen backing and layer height |

`FDM_LAYER_MM`, material, light and flow fields describe the simulation. Select the corresponding machine settings in the slicer yourself. Use whole layer increments. Changing the nozzle can require changing the layer height and profile. The 3MF model is separate from the paper PNG and its `coverage.json`.

## Compare lighting without changing the mesh

Enable **Compare 8 light directions** for 3MF export or set `FDM_LIGHT_STUDY = True`. Open `proof.html` and select **3D light**. The first view matches your export light. Seven more views advance in 45° steps around the disk. Each uses the same material field, thickness, tilt, viewing direction and distance. Changing the light in the regular editor can instead change the width allocation.

`lighting.csv` records the azimuth, tilt, viewing distance, mean ΔE00 and 95th percentile ΔE00. The scores always use the distance-filtered image. The distance checkbox changes the displayed view only. **Show lowest** picks the smallest mean among the eight sampled directions. The sample 200 mm portrait scores 10.81 at 135° and 11.33 at 315°. A real display may have multiple lights, a different surface finish or a different spool response. Measure a test print before choosing a permanent installation.

## Further reading

[DTU research on FDM filament appearance](https://orbit.dtu.dk/en/publications/optical-properties-and-appearance-of-fused-deposition-modelling-f/) discusses neighboring segments and substrate effects. [A study of PLA translucency](https://pubmed.ncbi.nlm.nih.gov/39458689/) explores process dependence. [Google Filament's rendering reference](https://google.github.io/filament/main/filament.html) covers the microfacet model. These sources motivate the approximation. They do not calibrate the included values. The model container follows the [3MF Core specification](https://3mf.io/wp-content/uploads/sites/55/2025/02/3MF_Core_Specification_v1.3.0.pdf).
