"""A reflective, layered filament model and a constrained four-material solver."""

from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import ImageColor
from scipy.ndimage import gaussian_filter
from scipy.spatial import cKDTree

from .color_error import delta_e00, lab, resize_float, rgb_image
from .geometry import LINEAR_BYTE, linear, load_source


def color(value):
    return linear(np.asarray(ImageColor.getrgb(value), float) / 255)


def direction(tilt, azimuth):
    t, a = np.radians([tilt, azimuth])
    return np.array([np.sin(t) * np.cos(a), np.sin(t) * np.sin(a), np.cos(t)])


def settings_data(s):
    keys = (
        "FILAMENT_COLORS",
        "FDM_FINISH",
        "FDM_ROUGHNESS",
        "FDM_IOR",
        "FDM_ATTENUATION",
        "FDM_OPACITY",
        "FDM_ANISOTROPY",
        "FDM_FLOW",
        "FDM_SPREAD_MM",
        "FDM_LAYER_MM",
        "FDM_LIGHT",
        "FDM_LIGHT_ANGLE",
        "FDM_LIGHT_AZIMUTH",
        "FDM_VIEW_ANGLE",
        "FDM_VIEW_AZIMUTH",
        "FDM_AMBIENT",
        "FDM_BACKDROP",
        "FDM_SCATTER_MM",
        "FDM_DISTANCE_MM",
        "FDM_ACUITY_ARCMIN",
        "FDM_OPTICAL",
    )
    data = {k: getattr(s, k) for k in keys}
    for key in (
        "FDM_ROUGHNESS",
        "FDM_IOR",
        "FDM_ATTENUATION",
        "FDM_FLOW",
        "FDM_SPREAD_MM",
    ):
        a = np.asarray(data[key], float)
        if (
            a.shape != (4,)
            or not np.all(np.isfinite(a))
            or a.min() < 0
            or (key != "FDM_SPREAD_MM" and a.min() <= 0)
        ):
            raise ValueError(key)
    if not (
        len(s.FILAMENT_COLORS) == 4
        and min(s.FDM_IOR) >= 1
        and 0 <= s.FDM_ANISOTROPY < 0.95
        and 0 <= s.FDM_AMBIENT <= 1
        and 0 <= s.FDM_LIGHT_ANGLE <= 85
        and 0 <= s.FDM_VIEW_ANGLE <= 85
        and s.FDM_OPACITY > 0
        and 0 < s.FDM_LAYER_MM <= s.NOZZLE_MM
        and min(s.FDM_ACUITY_ARCMIN, s.FDM_SCATTER_MM, s.FDM_DISTANCE_MM) >= 0
    ):
        raise ValueError("Check filament, light, layer height and viewing parameters.")
    key = (s.BASE_INK, round(s.BASE_MM, 4), round(s.RELIEF_MM, 4))
    data["measured_stack"] = s.FDM_SWATCHES.get(key)
    data["warnings"] = []
    if any(
        abs(v / s.FDM_LAYER_MM - round(v / s.FDM_LAYER_MM)) > 1e-5
        for v in [s.BASE_MM, s.RELIEF_MM]
    ):
        data["warnings"].append(
            "Thickness is not a multiple of the assumed layer height. Verify the sliced layers."
        )
    return data


def palette(s, theta, measured=None):
    """Linear RGB by local radial angle. Column 4 is the uncovered backing."""
    L = direction(s.FDM_LIGHT_ANGLE, s.FDM_LIGHT_AZIMUTH)
    V = direction(s.FDM_VIEW_ANGLE, s.FDM_VIEW_AZIMUTH)
    H = L + V
    H /= np.linalg.norm(H)

    def expand(v):
        a = np.asarray(v)
        return np.concatenate([a, a[s.BASE_INK : s.BASE_INK + 1]])

    index = expand(s.FDM_IOR)

    def travel(cos):
        return 1 / np.sqrt(1 - (1 - cos * cos) / index**2)

    # Approximate the two-way path in translucent layers using Snell's law.
    mu = expand(s.FDM_ATTENUATION) * s.FDM_OPACITY * (travel(L[2]) + travel(V[2]))
    solid = expand([color(c) for c in s.FILAMENT_COLORS])
    base = solid[4] + (color(s.FDM_BACKDROP) - solid[4]) * np.exp(-mu[4] * s.BASE_MM)
    diffuse = solid + (base - solid) * np.exp(-mu[:, None] * s.RELIEF_MM)
    diffuse[4] = base
    if measured is not None:
        if len(measured) != 4:
            raise ValueError("Expected four measured patch colors.")
        diffuse[:4] = [color(v) for v in measured]
    # Anisotropic GGX, separable Smith masking and Schlick Fresnel.
    rough = {"matte": 0.79, "satin": 0.57, "glossy": 0.34}[s.FDM_FINISH]
    alpha = np.clip(rough * expand(s.FDM_ROUGHNESS), 0.18, 1.0) ** 2
    stretch = np.sqrt(1 - s.FDM_ANISOTROPY)
    ax, ay = alpha / stretch, alpha * stretch
    a = np.asarray(theta)[:, None]

    def local(v):
        return np.cos(a) * v[0] + np.sin(a) * v[1], np.cos(a) * v[1] - np.sin(a) * v[0]

    x, y = local(H)
    D = 1 / (np.pi * ax * ay * ((x / ax) ** 2 + (y / ay) ** 2 + H[2] ** 2) ** 2)

    def visibility(v):
        x, y = local(v)
        return 2 / (1 + np.sqrt(1 + ((x * ax) ** 2 + (y * ay) ** 2) / v[2] ** 2))

    f0 = ((index - 1) / (index + 1)) ** 2
    F = f0 + (1 - f0) * (1 - np.dot(V, H)) ** 5
    specular = D * visibility(L) * visibility(V) * F / (4 * L[2] * V[2])
    direct = L[2] * ((1 - F[:, None]) * diffuse + np.pi * specular[:, :, None])
    return np.clip(
        (s.FDM_AMBIENT * diffuse + (1 - s.FDM_AMBIENT) * direct) * color(s.FDM_LIGHT),
        0,
        1,
    )


def deposited(w, s, pitch):
    """Relative projected widths after flow and lateral spread in a fixed pitch."""
    corner = (1 - np.pi / 4) * s.FDM_LAYER_MM
    effective = (
        corner
        + np.maximum(0, w * pitch - corner) * np.asarray(s.FDM_FLOW)
        + 2 * np.asarray(s.FDM_SPREAD_MM)
    )
    return effective / effective.sum(-1, keepdims=True)


def target(source, s, n):
    path = Path(source)
    return _resized(
        path,
        path.stat().st_mtime_ns,
        max(s.SIZE, s.NATIVE_LIMIT if s.NATIVE_SIZE else 0),
        n,
        s.FRAME,
    )


@lru_cache(maxsize=5)
def _resized(source, mtime_ns, limit, n, frame):
    im = load_source(
        source, SimpleNamespace(FRAME=frame, SIZE=limit, NATIVE_SIZE=False)
    )
    dims = tuple(max(1, round(v * n / max(im.size))) for v in im.size)
    rgb = np.asarray(im)
    return np.stack(
        [resize_float(LINEAR_BYTE[v], dims) for v in rgb.transpose(2, 0, 1)], axis=-1
    )


def optimize_field(source, s, pitch, minimum, measured, draft=False):
    """Find feasible area mixtures in Lab, rerank neighbors by ΔE00."""
    n, steps, bins = (132, 8, 32) if draft else (256, 16, 64)
    rgb = target(source, s, n)
    rgb = gaussian_filter(rgb, (n * pitch * 0.18 / s.FDM_DIAMETER,) * 2 + (0,))
    ref = lab(rgb).reshape(-1, 3)
    h, w = rgb.shape[:2]
    y, x = np.mgrid[:h, :w] + 0.5
    y -= h / 2
    x -= w / 2
    angle = np.arctan2(-y, x) % np.pi
    sector = np.floor(angle * bins / np.pi).astype(int).ravel() % bins
    table = palette(s, (np.arange(bins) + 0.5) * np.pi / bins, measured)
    samples = (
        np.array(
            [
                (c, m, y, steps - c - m - y)
                for c in range(steps + 1)
                for m in range(steps + 1 - c)
                for y in range(steps + 1 - c - m)
            ],
            float,
        )
        / steps
    )
    weights = minimum + (1 - 4 * minimum) * samples
    actual = deposited(weights, s, pitch)
    result = np.empty((h * w, 4))
    for k, materials in enumerate(table):
        idx = np.flatnonzero(sector == k)
        values = lab(actual @ materials[:4])
        ids = cKDTree(values).query(ref[idx], k=5)[1]
        errors = delta_e00(ref[idx, None, :], values[ids])
        result[idx] = samples[ids[np.arange(len(idx)), errors.argmin(1)]]
    return gaussian_filter(result.reshape(h, w, 4), (0.8, 0.8, 0)), n / s.FDM_DIAMETER


def crop(image, rect):
    if rect is None:
        return image
    n = len(image)
    w, h = np.maximum(1, np.rint(n * rect.size / max(rect.size)).astype(int))
    return image[(n - h) // 2 : (n - h) // 2 + h, (n - w) // 2 : (n - w) // 2 + w]


def proof(s, field, measured, size):
    """Render the deposited widths with backing exposure, then integrate scattered light."""
    _, _, u, limits, rect = field
    p = limits[0, -1] - limits[0, 0]
    w = deposited(np.diff(limits, axis=1) / p, s, p)
    bounds = limits[:, 0, None] + p * np.cumsum(w, axis=1)
    lut = palette(s, np.arange(1440) * np.pi / 720, measured)
    grid = (np.arange(size) + 0.5 - size / 2) * s.FDM_DIAMETER / (size * 0.96)
    out = np.ones((size, size, 3), np.float32) * 0.947
    for j in range(0, size, 64):
        x, y = grid[None, :], -grid[j : j + 64, None]
        r = np.hypot(x, y)
        a = (np.arctan2(y, x) / (2 * np.pi)) % 1.0
        t = a + np.floor((r - limits[0, 0]) / p - a)
        valid = (t >= 0) & (t <= u[-1])
        sector = np.rint(a * 1440).astype(int) % 1440
        raw = out[j : j + 64]
        inside = rect.inside(x, y) if rect else r <= s.FDM_DIAMETER / 2
        if rect:
            valid &= rect.painted(x, y)
        raw[inside] = lut[sector[inside], 4]
        idx = sum(
            (r[valid] > np.interp(t[valid], u, bounds[:, k])).astype(int)
            for k in (0, 1, 2)
        )
        raw[valid] = lut[sector[valid], idx]
    return gaussian_filter(
        crop(out, rect), (s.FDM_SCATTER_MM * size * 0.96 / s.FDM_DIAMETER,) * 2 + (0,)
    )


def observe(source, s, render, pitch):
    h, w = render.shape[:2]
    my, mx = round(h * 0.02), round(w * 0.02)
    area = render[my : h - my, mx : w - mx]
    n = 320
    ref = target(source, s, n)
    sim = np.stack(
        [resize_float(x, ref.shape[1::-1]) for x in area.transpose(2, 0, 1)], axis=2
    )
    sigma = s.FDM_DISTANCE_MM * np.tan(np.radians(s.FDM_ACUITY_ARCMIN / 60))
    blur = (n * sigma / s.FDM_DIAMETER,) * 2 + (0,)
    perceived = gaussian_filter(sim, blur)
    errors = delta_e00(lab(gaussian_filter(ref, blur)), lab(perceived))
    y, x = np.mgrid[:n, :n] + 0.5 - n / 2
    valid = (
        np.hypot(x, y) < n * 0.5 if s.FRAME == "circle" else np.ones(errors.shape, bool)
    )
    return rgb_image(perceived), {
        "mean": float(errors[valid].mean()),
        "p95": float(np.percentile(errors[valid], 95)),
        "sigma_mm": float(sigma),
        "grid_px": n,
    }
