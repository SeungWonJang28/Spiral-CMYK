"""Variable-radius disk sweeps. The same samples feed the movie, PNG, and report."""

import json
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from numba import njit
from PIL import Image

from .media import ink_table
from .quality import camera, png, sampling

# Short GIL-free kernels share a bounded pool across previews and exports.
_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="spiral")


@njit(cache=True, nogil=True)
def _sweep(
    path,
    start,
    stop,
    bit,
    scale,
    samples,
    mask,
    summed,
    view,
    table,
    encode,
    hist,
    y_start,
    y_stop,
):
    """Rasterize [start, stop) segments, with widths interpolated in each segment.

    At subpixel P test min_t |P-A-t(B-A)|² - (r0+t(r1-r0))² <= 0.
    The minimum is either at an endpoint or at a stationary point in [0,1].
    """
    H, W = mask.shape
    for k in range(start, stop):
        y0 = path[k, 2] * scale + H * 0.5 - 0.5
        y1 = path[k + 1, 2] * scale + H * 0.5 - 0.5
        r0 = path[k, 3] * scale * 0.5
        r1 = path[k + 1, 3] * scale * 0.5
        if max(r0, r1) <= 0:
            continue
        ymin = max(y_start, math.ceil(min(y0 - r0, y1 - r1)))
        ymax = min(y_stop - 1, math.floor(max(y0 + r0, y1 + r1)))
        if ymin > ymax:
            continue
        x0 = path[k, 1] * scale + W * 0.5 - 0.5
        x1 = path[k + 1, 1] * scale + W * 0.5 - 0.5
        dx, dy, dr = x1 - x0, y1 - y0, r1 - r0
        aa = dx * dx + dy * dy - dr * dr
        xmin = max(0, math.ceil(min(x0 - r0, x1 - r1)))
        xmax = min(W - 1, math.floor(max(x0 + r0, x1 + r1)))
        for y in range(ymin, ymax + 1):
            v = y - y0
            for x in range(xmin, xmax + 1):
                old = mask[y, x]
                if old == 255 or old & bit:
                    continue
                u = x - x0
                b = u * dx + v * dy + r0 * dr
                if aa > 0:
                    t = min(1.0, max(0.0, b / aa))
                else:
                    t = 1.0 if r1 > r0 else 0.0
                if (u - t * dx) ** 2 + (v - t * dy) ** 2 > (r0 + t * dr) ** 2:
                    continue
                new = old | bit
                mask[y, x] = new
                if summed is None:
                    continue
                hist[old] -= 1
                hist[new] += 1
                j, i = y // samples, x // samples
                for c in range(3):
                    val = summed[j, i, c] + table[new, c] - table[old, c]
                    summed[j, i, c] = val
                    view[j, i, c] = encode[val]


@njit(cache=True, nogil=True)
def _resolve(mask, n, table, encode, summed, view, valid, lo, hi):
    """A batch needs linear RGB and the histogram only once, after all inks."""
    hist = np.zeros(16, np.int64)
    for j in range(lo, hi):
        for i in range(summed.shape[1]):
            a = b = c = inside = 0
            for y in range(j * n, (j + 1) * n):
                for x in range(i * n, (i + 1) * n):
                    m = mask[y, x]
                    if m == 255:
                        m = 0
                    else:
                        hist[m] += 1
                        inside += 1
                    a += table[m, 0]
                    b += table[m, 1]
                    c += table[m, 2]
            summed[j, i, 0] = a
            summed[j, i, 1] = b
            summed[j, i, 2] = c
            view[j, i, 0] = encode[a]
            view[j, i, 1] = encode[b]
            view[j, i, 2] = encode[c]
            valid[j, i] = inside
    return hist


@njit(cache=True, nogil=True)
def _counts(mask, scale, pitch, n, channels, lo, hi):
    # Total, first pitch, second pitch, beyond. 255 is outside the artwork.
    H, W = mask.shape
    bins = np.zeros((4, 16), np.int64)
    p2 = (pitch * scale) ** 2
    for row in range(lo, hi):
        for col in range(W // n):
            cyan = magenta = yellow = black = overlap = 0
            for y in range(row * n, (row + 1) * n):
                for x in range(col * n, (col + 1) * n):
                    m = mask[y, x]
                    if m == 255:
                        continue
                    cyan += m & 1
                    magenta += (m >> 1) & 1
                    yellow += (m >> 2) & 1
                    black += (m >> 3) & 1
                    overlap += int((m & (m - 1)) != 0)
                    r2 = (x + 0.5 - W * 0.5) ** 2 + (y + 0.5 - H * 0.5) ** 2
                    i = 1 if r2 < p2 else (2 if r2 < 4 * p2 else 3)
                    bins[0, m] += 1
                    bins[i, m] += 1
            channels[0, row, col] = cyan
            channels[1, row, col] = magenta
            channels[2, row, col] = yellow
            channels[3, row, col] = black
            channels[4, row, col] = overlap
    return bins


@njit(cache=True, nogil=True)
def _reset_band(mask, left, start, stop):
    """Clear the active span of each row and leave the exterior sentinel intact."""
    for j in range(start, stop):
        margin = left[j]
        mask[j, margin : mask.shape[1] - margin] = 0


class Surface:
    def __init__(self, size, dimensions, s):
        self.s = s
        self.size = size
        self.dims = dimensions
        n = s.SAMPLES
        self.scale = (max(size) * (1 - 2 * s.MARGIN) / s.PAPER_MM) * n
        W, H = size[0] * n, size[1] * n
        self.mask = np.full((H, W), 255, np.uint8)
        self._maps = None
        self.valid = np.empty((size[1], size[0]), np.uint8)
        self._bands = (
            [(size[1] * j // 4, size[1] * (j + 1) // 4) for j in range(4)]
            if size[1] >= 128
            else [(0, size[1])]
        )
        # The rectangular and circular domains both have a single symmetric
        # interval per scanline. Compute the left boundary once in O(H log W).
        x = (np.arange((W + 1) // 2) + 0.5 - W * 0.5) / self.scale
        y = (np.arange(H) + 0.5 - H * 0.5) / self.scale
        if s.FRAME == "circle":
            r2 = (s.PAPER_MM * 0.5) ** 2
            self.left = np.searchsorted(-x * x, y * y - r2)
            # Retest the two neighboring samples using the same order of
            # floating-point operations as the circle inclusion test.
            k = np.maximum(self.left - 1, 0)
            self.left -= (self.left > 0) & (x[k] * x[k] + y * y <= r2)
            k = np.minimum(self.left, len(x) - 1)
            self.left += (self.left < len(x)) & (x[k] * x[k] + y * y > r2)
        else:
            self.left = np.where(
                np.abs(y) <= dimensions[1] / 2,
                np.count_nonzero(np.abs(x) > dimensions[0] / 2),
                len(x),
            )
        self.samples_inside = int(np.maximum(0, W - 2 * self.left).sum())
        _reset_band(self.mask, self.left, 0, H)
        self.hist = np.zeros(16, np.int64)
        self.table = ink_table(s)
        # Integral sums per output pixel avoid cumulative rounding in overlaps.
        self.summed = np.empty((size[1], size[0], 3), np.int32)
        self.view = np.empty_like(self.summed, dtype=np.uint8)
        # Compact encoded table: 65536 linear levels, each spanning n² sums.
        a = np.arange(65536) / 65535.0
        srgb = np.where(a <= 0.0031308, 12.92 * a, 1.055 * a ** (1 / 2.4) - 0.055)
        self.encode = np.repeat(np.rint(255 * srgb).astype("uint8"), n * n)
        self._paper()

    def compose(self, paths):
        """Build disjoint row bands, keeping the original sweep for playback."""
        self._maps = None
        n = self.s.SAMPLES

        def band(bounds):
            lo, hi = bounds
            _reset_band(self.mask, self.left, lo * n, hi * n)
            for c, path in enumerate(paths):
                _sweep(
                    path,
                    0,
                    len(path) - 1,
                    1 << c,
                    self.scale,
                    n,
                    self.mask,
                    None,
                    None,
                    None,
                    None,
                    None,
                    lo * n,
                    hi * n,
                )
            return _resolve(
                self.mask,
                n,
                self.table,
                self.encode,
                self.summed,
                self.view,
                self.valid,
                lo,
                hi,
            )

        self.hist[:] = sum(_POOL.map(band, self._bands))

    def separations(self):
        """Cache integer hit counts for all five maps, FDM and the area report."""
        if self._maps is None:
            w, h = self.size
            channels = np.empty((5, h, w), np.uint8)

            def band(bounds):
                return _counts(
                    self.mask,
                    self.scale,
                    self.s.PITCH_MM,
                    self.s.SAMPLES,
                    channels,
                    *bounds,
                )

            regions = sum(_POOL.map(band, self._bands))
            self._maps = channels, regions
        return self._maps

    def clear(self):
        self._maps = None
        _reset_band(self.mask, self.left, 0, len(self.mask))
        self._paper()

    def _paper(self):
        self.hist[:] = 0
        self.hist[0] = self.samples_inside
        self.summed[:] = self.table[0] * self.s.SAMPLES**2
        self.view[:] = self.encode[self.summed[0, 0]]

    def draw(self, path, a, b, channel):
        self._maps = None
        _sweep(
            path,
            a,
            b,
            1 << channel,
            self.scale,
            self.s.SAMPLES,
            self.mask,
            self.summed,
            self.view,
            self.table,
            self.encode,
            self.hist,
            0,
            self.mask.shape[0],
        )

    def image(self):
        return Image.fromarray(self.view)

    def report(self, *, total_only=False):
        hist = self.hist[None, :] if total_only else self.separations()[1]
        assert np.array_equal(hist[0], self.hist)
        names = [
            "".join(c for j, c in enumerate("CMYK") if (m >> j) & 1) or "paper"
            for m in range(16)
        ]
        out = {}
        for region, counts in zip(
            ("total", "center_0_1p", "ring_1_2p", "outside_2p"), hist
        ):
            area = counts / self.scale**2
            denom = float(area.sum())
            if not denom:
                continue
            multiple = sum(area[m] for m in range(16) if m & (m - 1))
            by_ink = {
                c: sum(area[m] for m in range(16) if m & (1 << i))
                for i, c in enumerate("CMYK")
            }
            out[region] = {
                "area_mm2": denom,
                "paper_pct": 100 * area[0] / denom,
                "ink_union_pct": 100 * (1 - area[0] / denom),
                "overlap_pct": 100 * multiple / denom,
                "channel_mm2": by_ink,
                "channel_pct": {c: 100 * v / denom for c, v in by_ink.items()},
                "states_mm2": dict(zip(names, area)),
                "states_pct": dict(zip(names, 100 * area / denom)),
            }
        return out

    def save_maps(self, folder):
        n = self.s.SAMPLES
        channels, _ = self.separations()
        lut = np.rint(np.arange(n * n + 1) / (n * n) * 255).astype(np.uint8)

        def save_one(pair):
            name, counts = pair
            Image.fromarray(lut[counts]).save(folder / (name + ".png"))

        list(_POOL.map(save_one, zip(("C", "M", "Y", "K", "overlap"), channels)))


class Drawing:
    def __init__(self, settings, source, progress=None, *, complete=False):
        from .geometry import load_source, validate
        from .media import validate_media
        from .optimize import solve, variant

        s = self.s = variant(settings)
        validate(s)
        validate_media(s)
        self.source = Path(source)
        im = load_source(source, s)
        self.quality = sampling(s, im.info["source_size"])
        if progress is None:
            progress = lambda msg: print(msg, flush=True)
        self.paths, self.surface, self.stats, self.proofs, self.errors = solve(
            im, s, progress, complete
        )
        self.turns = self.paths[0][-1, 0]
        self.frames = max(4, round(s.SECONDS * s.FPS))
        self.order = ["CMYK".index(c) for c in s.COLOR_ORDER]
        self.folder = (
            Path(s.OUTPUT)
            / self.source.stem
            / (
                "_".join(
                    (
                        s.FRAME,
                        s.LANES,
                        s.DEVICE,
                        "optimized" if s.OPTIMIZE else "initial",
                    )
                )
            )
        )
        self.index = [len(path) - 1 for path in self.paths] if complete else [0] * 4
        self.frame = self.frames if complete else 0
        self.mode = s.PLAY_MODE

    def set_mode(self, mode):
        if mode not in ("simultaneous", "sequential"):
            raise ValueError("재생 모드를 확인하세요.")
        self.mode = mode
        self.advance(0)

    def fractions(self, frame):
        x = min(1.0, max(0.0, frame / self.frames))
        if self.mode == "simultaneous":
            return [x] * 4
        f = [0.0] * 4
        for j, c in enumerate(self.order):
            duration = 1.0 - self.s.ZOOM_RESET if self.s.FOLLOW else 1.0
            f[c] = min(1.0, max(0.0, (4 * x - j) / duration))
        return f

    def stage(self):
        if self.mode == "simultaneous":
            return "CMYK", self.frame / self.frames
        stage = min(3, 4 * self.frame // self.frames)
        c = self.order[stage]
        return "CMYK"[c], self.fractions(self.frame)[c]

    def advance(self, frame):
        frame = min(self.frames, max(0, int(frame)))
        if frame < self.frame:
            self.surface.clear()
            self.index = [0] * 4
        fractions = self.fractions(frame)
        for c in self.order:
            points = self.paths[c]
            f = fractions[c]
            stop = (
                len(points) - 1
                if f >= 1
                else max(
                    0,
                    int(np.searchsorted(points[:, 0], self.turns * f, side="right"))
                    - 1,
                )
            )
            if stop > self.index[c]:
                self.surface.draw(points, self.index[c], stop, c)
                self.index[c] = stop
        self.frame = frame

    def save(self):
        if self.frame != self.frames:
            raise ValueError("아직 완성되지 않았습니다.")
        folder = self.folder
        folder.mkdir(parents=True, exist_ok=True)
        jobs = [
            _POOL.submit(
                png, self.surface.image(), folder / "spiral.png", self.quality["ppi"]
            )
        ]
        for name, im in self.proofs.items():
            jobs.append(_POOL.submit(im.save, folder / (name + ".png")))
        self.surface.save_maps(folder)
        for job in jobs:
            job.result()
        params = {
            k: v
            for k, v in vars(self.s).items()
            if k.isupper() and k not in ("ROOT", "OUTPUT", "IMAGE", "FDM_SWATCHES")
        }
        params["PLAY_MODE"] = self.mode
        report = {
            "source": self.source.name,
            "settings": params,
            "grid_step_mm": 1 / self.surface.scale,
            "turns": self.turns,
            "path_length_mm": {
                c: float(np.linalg.norm(np.diff(a[:, 1:3], axis=0), axis=1).sum())
                for c, a in zip("CMYK", self.paths)
            },
            "quality": self.quality,
            "coverage": self.surface.report(),
            "optimization": self.stats,
            "path_columns": [
                "turns",
                "x_mm",
                "y_mm",
                "dry_width_mm",
                "drive",
                "contact_width_mm",
                "lane_mm",
                "command_mm",
            ],
        }
        (folder / "coverage.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8"
        )
        if self.s.SAVE_PATHS:
            np.savez_compressed(folder / "paths.npz", **dict(zip("CMYK", self.paths)))
        return report

    def preview(self, size, follow=False):
        return camera(self, size, follow)
