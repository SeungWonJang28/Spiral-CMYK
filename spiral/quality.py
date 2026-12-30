"""Sampling policy, lossless output and a linear-light tracking camera."""

from math import ceil, floor

import numpy as np
from numba import njit
from PIL import Image, ImageCms

from .media import footprint


def sampling(s, source_size):
    """Resolve output resolution separately from the draft and the search grid."""
    requested = s.SIZE
    if s.NATIVE_SIZE:
        s.SIZE = max(s.SIZE, min(max(source_size), s.NATIVE_LIMIT))
    span = s.PAPER_MM / (1 - 2 * s.MARGIN)
    width = footprint(np.full((1, 4), s.MIN_WIDTH_MM), s)[2].min()
    feature = min(s.PITCH_MM / 4, width if width > 0 else s.PITCH_MM / 16)
    required = ceil(2 * span / (s.SIZE * feature))
    if s.AUTO_SAMPLE:
        budget = max(1, s.GRID_LIMIT // s.SIZE)
        s.SAMPLES = max(s.SAMPLES, min(12, budget, required))
    warnings = []
    if s.SAMPLES < required:
        warnings.append("Thin strokes may be undersampled. Increase size or samples.")
    if s.PITCH_MM * s.SIZE / span < 8:
        warnings.append(
            "Fewer than eight output pixels per pitch. Increase the PNG size."
        )
    if s.SIZE < max(source_size):
        warnings.append("Source exceeds the output size. The input file is unchanged.")
    return {
        "source_px": source_size,
        "requested_px": requested,
        "actual_px": s.SIZE,
        "samples": s.SAMPLES,
        "thin_line_mm": float(width),
        "pixels_per_pitch": s.PITCH_MM * s.SIZE / span,
        "ppi": 25.4 * s.SIZE / span,
        "warnings": warnings,
    }


def png(image, path, ppi):
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    image.save(
        path, format="PNG", icc_profile=profile, dpi=(ppi, ppi), compress_level=5
    )


def camera_ratio(d, follow):
    if not follow:
        return 1.0
    stage, progress = d.stage()
    turn = d.s.ZOOM_RESET if d.mode == "sequential" else 0.0
    phase = min(1.0, d.frame / d.frames)
    phase = (phase * 4) % 1 if turn and phase < 1 else phase
    start = d.s.ZOOM_START
    if turn and phase > 1 - turn and stage != d.s.COLOR_ORDER[-1]:
        # Finish the pass, then ease back to the origin before the next nib touches down.
        u = (phase - 1 + turn) / turn
        return 1.0 - (1.0 - start) * u * u * (3.0 - 2.0 * u)
    extent = 1.0 if d.s.FRAME == "circle" else 2 * d.turns * d.s.PITCH_MM / d.s.PAPER_MM
    return min(1.0, start + progress * extent)


@njit(cache=True, nogil=True)
def _box_filter(mask, summed, table, lut, width, height, ratio, n, result, j0, j1):
    # At close range use individual ink states. At wide angles integrate
    # the already accumulated linear-light pixels. Never enlarge a JPEG.
    fine = summed.shape[1] * ratio < width * 1.25
    scale = n if fine else 1
    W, H = summed.shape[1] * scale, summed.shape[0] * scale
    sx, sy = W * ratio / width, H * ratio / height
    ox, oy = W * (1 - ratio) / 2, H * (1 - ratio) / 2
    norm = 1.0 / (sx * sy * (1 if fine else n * n))
    for j in range(j0, j1):
        top = oy + sy * j
        bot = top + sy
        for i in range(width):
            left = ox + sx * i
            right = left + sx
            r, g, b = 0.0, 0.0, 0.0
            for y in range(max(0, floor(top)), min(H, ceil(bot))):
                dy = min(y + 1.0, bot) - max(float(y), top)
                for x in range(max(0, floor(left)), min(W, ceil(right))):
                    weight = dy * (min(x + 1.0, right) - max(float(x), left))
                    if fine:
                        m = mask[y, x]
                        if m == 255:
                            m = 0
                        r += weight * table[m, 0]
                        g += weight * table[m, 1]
                        b += weight * table[m, 2]
                    else:
                        r += weight * summed[y, x, 0]
                        g += weight * summed[y, x, 1]
                        b += weight * summed[y, x, 2]
            result[j, i, 0] = lut[min(65535, round(r * norm))]
            result[j, i, 1] = lut[min(65535, round(g * norm))]
            result[j, i, 2] = lut[min(65535, round(b * norm))]


def camera_pixels(d, size, follow):
    from .raster import _POOL

    sf = d.surface
    n = sf.s.SAMPLES
    ratio = max(camera_ratio(d, follow), min(1.0, max(size) / max(sf.mask.shape)))
    width, height = size
    # The filter writes to disjoint rows of the same frame, without tile seams.
    result = np.empty((height, width, 3), np.uint8)

    def paint(bounds):
        _box_filter(
            sf.mask,
            sf.summed,
            sf.table,
            sf.encode[:: n * n],
            width,
            height,
            ratio,
            n,
            result,
            *bounds,
        )

    if width * height < 200000:
        paint((0, height))
    else:
        bands = [(height * i // 4, height * (i + 1) // 4) for i in range(4)]
        list(_POOL.map(paint, bands))
    return result


def camera(d, size, follow):
    return Image.fromarray(camera_pixels(d, size, follow))
