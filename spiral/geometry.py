"""Shared spiral cells, ordered lanes, and variable-width pen paths."""

import warnings
from io import BytesIO
from pathlib import Path

import numpy as np
from numba import njit
from PIL import Image, ImageCms, ImageOps

TAU = 2 * np.pi
FORMATS = {".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".webp"}


def choose_image(s):
    if s.IMAGE:
        path = Path(s.IMAGE).expanduser()
        if not path.is_absolute():
            path = s.ROOT / path
    else:
        folder = s.ROOT / "img"
        folder.mkdir(exist_ok=True)
        available = (
            p
            for p in folder.iterdir()
            if p.is_file()
            and p.suffix.lower() in FORMATS
            and not p.name.startswith(".")
        )
        path = max(
            available,
            key=lambda p: (p.stat().st_mtime_ns, p.name),
            default=s.ROOT / "samples/VanGogh.jpg",
        )
    if not path.is_file():
        raise FileNotFoundError(
            f"이미지를 찾지 못했습니다. settings.py의 IMAGE를 확인하세요. {path}"
        )
    return path


def validate(s):
    if s.FRAME not in ("circle", "full") or s.LANES not in ("fixed", "adaptive"):
        raise ValueError("FRAME 또는 LANES 설정을 확인하세요.")
    if not (
        1 <= s.SAMPLES <= 12
        and s.SIZE >= 128
        and s.FPS >= 1
        and s.SECONDS > 0
        and s.MOVIE_SIZE >= 128
        and s.PAPER_MM > 0
        and 0 < s.PITCH_MM <= s.PAPER_MM / 4
        and 0 < s.STEP_MM <= s.PITCH_MM / 2
        and s.PRESSURE > 0
        and s.TONE > 0
        and 0 <= s.MIN_WIDTH_MM <= s.MAX_WIDTH_MM
        and s.MAX_WIDTH_MM > 0
        and s.MIN_WIDTH_MM <= s.PITCH_MM / 4
    ):
        raise ValueError(
            "크기, 선폭, 피치, 시간 설정을 확인하세요. 최소 선폭은 피치의 1/4 이하입니다."
        )


def load_source(path, s):
    with Image.open(path) as src:
        im = ImageOps.exif_transpose(src)
        alpha = im.convert("RGBA").getchannel("A") if im.has_transparency_data else None
        profile = im.info.get("icc_profile")
        if profile:
            try:
                mode = "CMYK" if im.mode == "CMYK" else "RGB"
                im = ImageCms.profileToProfile(
                    im.convert(mode),
                    ImageCms.ImageCmsProfile(BytesIO(profile)),
                    ImageCms.createProfile("sRGB"),
                    outputMode="RGB",
                )
            except (ImageCms.PyCMSError, OSError, ValueError):
                warnings.warn("내장 색상 프로파일을 읽지 못해 기본 변환을 사용합니다.")
        im = im.convert("RGB")
        if alpha is not None:
            im = Image.composite(im, Image.new("RGB", im.size, "white"), alpha)
        if s.FRAME == "circle":
            d = min(im.size)
            im = ImageOps.fit(im, (d, d))
        im.info["source_size"] = im.size
        limit = max(s.SIZE, s.NATIVE_LIMIT if s.NATIVE_SIZE else 0)
        im.thumbnail((limit, limit), Image.Resampling.LANCZOS)
        return im


def linear(rgb):
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)


# Only 256 input levels, so decoding a photograph never requires a
# full-size floating-point temporary for the nonlinear transfer function.
LINEAR_BYTE = linear(np.arange(256, dtype=np.float32) / 255)


@njit(cache=True, nogil=True)
def interpolate(img, x, y):
    """Bilinear interpolation with edge replication and bounded workspace."""
    h, w = img.shape[:2]
    out = np.empty((len(x), 3), np.float64)
    for k in range(len(x)):
        u = min(w - 1, max(0.0, x[k]))
        v = min(h - 1, max(0.0, y[k]))
        i, j = int(u), int(v)
        ii, jj = min(i + 1, w - 1), min(j + 1, h - 1)
        a, b = u - i, v - j
        for c in range(3):
            out[k, c] = (1 - b) * ((1 - a) * img[j, i, c] + a * img[j, ii, c]) + b * (
                (1 - a) * img[jj, i, c] + a * img[jj, ii, c]
            )
    return out


def common_cells(s, end):
    # Invert a monotonically increasing reference arc-length table. Using the
    # outer lane as guide also bounds the segment length on the inner lanes.
    a = np.linspace(-0.75, end, int((end + 0.75) * 128) + 2)
    z = TAU * (a + 1)
    length = s.PITCH_MM / (2 * TAU) * (z * np.hypot(1, z) + np.arcsinh(z))
    u = np.interp(np.arange(length[0], length[-1], s.STEP_MM), length, a)
    q = np.arange(4) / 4
    return np.unique(np.r_[u, -q, end - q])


def target_cells(im, u, s):
    """Five-point radial quadrature in linear light. Shared by all four inks."""
    img = LINEAR_BYTE[np.asarray(im)]
    scale = max(im.size) / s.PAPER_MM
    cx, cy = (np.array(im.size) - 1) / 2
    a = np.cos(TAU * u) * scale
    b = -np.sin(TAU * u) * scale
    color = np.zeros((len(u), 3))
    total = np.zeros(len(u))
    # Area element in polar coordinates is r dr dθ. The incomplete first
    # groups near the origin use only the available part of their radial span.
    left = np.maximum(0.0, u - 0.125)
    right = u + 0.875
    for x in (0.1, 0.3, 0.5, 0.7, 0.9):
        r = s.PITCH_MM * (left + (right - left) * x)
        color += interpolate(img, cx + a * r, cy + b * r) * r[:, None]
        total += r
    color /= total[:, None]
    # One-dimensional smoothing along the shared path, including turn seams.
    n = max(1, int(0.16 * s.PITCH_MM / s.STEP_MM + 0.5))
    if n > 1:
        kernel = np.hanning(n * 2 + 1)
        color = np.stack(
            [
                np.convolve(v, kernel / kernel.sum(), "valid")
                for v in np.pad(color, ((n, n), (0, 0)), mode="edge").T
            ],
            1,
        )
    return color


def allocation(rgb, u, s):
    # Ideal disjoint absorbers. A unit of K removes all three components.
    peak = rgb.max(1, keepdims=True)
    demand = np.maximum(0, np.c_[peak - rgb, 1 - peak])
    paper = np.maximum(0.0, 1 - demand.sum(1, keepdims=True))
    weights = demand + paper / 4
    weights /= weights.sum(1, keepdims=True)
    # Reserve a small channel for each ink, including in solid colors.
    reserve = max(s.RESERVE, s.MIN_WIDTH_MM / s.PITCH_MM)
    adaptive = reserve + (1 - 4 * reserve) * weights
    # Common fade, not four independent fades, keeps cell boundaries ordered.
    fade = np.clip(u / s.CENTER_TURNS, 0.0, 1.0)[:, None]
    fade = fade * fade * (3 - 2 * fade) if s.LANES == "adaptive" else 0.0
    lanes = 0.25 + (adaptive - 0.25) * fade
    room = lanes * (s.OVERPRINT_LIMIT if s.ALLOW_OVERPRINT else 1.0)
    widths = s.PITCH_MM * np.minimum(room, s.PRESSURE * demand)
    return widths, lanes
