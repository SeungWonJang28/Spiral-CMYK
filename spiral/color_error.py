"""CIEDE2000 under D65, on a common, normalized viewing grid in linear light."""

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, map_coordinates

from .geometry import LINEAR_BYTE
from .media import ink_table


def lab(rgb):
    xyz = (
        rgb
        @ np.array(
            [
                [0.4124564, 0.3575761, 0.1804375],
                [0.2126729, 0.7151522, 0.0721750],
                [0.0193339, 0.1191920, 0.9503041],
            ]
        ).T
    )
    z = np.maximum(0.0, xyz / np.array([0.95047, 1.0, 1.08883]))
    k = 6 / 29
    f = np.where(z > k**3, np.cbrt(z), z / (3 * k * k) + 4 / 29)
    x, y, z = np.moveaxis(f, -1, 0)
    return np.stack((116 * y - 16, 500 * (x - y), 200 * (y - z)), axis=-1)


def delta_e00(first, second):
    """CIEDE2000, kL=kC=kH=1. Input shape (...,3) with L*,a*,b*."""
    l1, a1, b1 = np.moveaxis(np.asarray(first, dtype=float), -1, 0)
    l2, a2, b2 = np.moveaxis(np.asarray(second, dtype=float), -1, 0)

    def chroma_term(c):
        t = (c / 25.0) ** 7
        return np.sqrt(t / (t + 1.0))

    g = 0.5 * (1 - chroma_term((np.hypot(a1, b1) + np.hypot(a2, b2)) * 0.5))
    a1, a2 = a1 * (1 + g), a2 * (1 + g)
    c1, c2 = np.hypot(a1, b1), np.hypot(a2, b2)
    h1, h2 = np.degrees(np.arctan2(b1, a1)) % 360, np.degrees(np.arctan2(b2, a2)) % 360
    gray = c1 * c2 == 0
    dh = h2 - h1
    dh = np.where(
        gray, 0.0, np.where(dh > 180, dh - 360, np.where(dh < -180, dh + 360, dh))
    )
    H = 2 * np.sqrt(c1 * c2) * np.sin(np.radians(dh / 2))
    L, C = (l1 + l2) / 2, (c1 + c2) / 2
    h = np.where(
        gray,
        h1 + h2,
        np.where(
            abs(h1 - h2) <= 180,
            (h1 + h2) / 2,
            (h1 + h2 + np.where(h1 + h2 < 360, 360, -360)) / 2,
        ),
    )
    cos = lambda d: np.cos(np.radians(d))
    t = (
        1
        - 0.17 * cos(h - 30)
        + 0.24 * cos(2 * h)
        + 0.32 * cos(3 * h + 6)
        - 0.20 * cos(4 * h - 63)
    )
    dl = (l2 - l1) / (1 + 0.015 * (L - 50) ** 2 / np.sqrt(20 + (L - 50) ** 2))
    dc = (c2 - c1) / (1 + 0.045 * C)
    dH = H / (1 + 0.015 * C * t)
    rt = -2 * chroma_term(C) * np.sin(np.radians(60 * np.exp(-(((h - 275) / 25) ** 2))))
    return np.sqrt(np.maximum(0.0, dl * dl + dc * dc + dH * dH + rt * dc * dH))


def resize_float(a, size):
    return np.asarray(
        Image.fromarray(np.asarray(a, dtype=np.float32)).resize(
            size, Image.Resampling.BILINEAR
        )
    )


def rgb_image(rgb):
    a = np.clip(rgb, 0, 1)
    code = np.where(a <= 0.0031308, 12.92 * a, 1.055 * a ** (1 / 2.4) - 0.055)
    return Image.fromarray(np.rint(255 * code).astype("uint8"))


class Observer:
    """Keep the same comparison grid for the search and the output-resolution pass."""

    def __init__(self, im, dims, s):
        side = min(s.SIZE, s.METRIC_SIZE)
        w, h = self.size = tuple(max(1, round(side * n / s.PAPER_MM)) for n in dims)
        self.scale = side * (1 - 2 * s.MARGIN) / s.PAPER_MM
        self.sigma = s.VIEW_SIGMA_MM * self.scale
        x = (np.arange(w) + 0.5 - w / 2) / self.scale
        y = (np.arange(h) + 0.5 - h / 2) / self.scale
        self.inside = (
            (x[None, :] ** 2 + y[:, None] ** 2 <= (s.PAPER_MM / 2) ** 2)
            if s.FRAME == "circle"
            else (abs(x[None, :]) <= dims[0] / 2) & (abs(y[:, None]) <= dims[1] / 2)
        )
        self.paper = ink_table(s)[0] / 65535.0
        res = np.asarray(im)
        tw, th = [max(1, round(self.scale * n)) for n in dims]
        coords = np.stack(
            np.meshgrid(
                (y / dims[1] + 0.5) * th - 0.5,
                (x / dims[0] + 0.5) * tw - 0.5,
                indexing="ij",
            )
        )
        src = np.stack(
            [
                map_coordinates(
                    resize_float(LINEAR_BYTE[v], (tw, th)),
                    coords,
                    order=1,
                    mode="nearest",
                )
                for v in res.transpose(2, 0, 1)
            ],
            axis=2,
        )
        self.target = self.blur(
            src * self.inside[:, :, None], self.inside.astype(float)
        )
        self.ref = lab(self.target)
        self.valid = {}
        self.luma = np.array([0.2126, 0.7152, 0.0722])
        self.edges = self.gradient(self.target)

    def gradient(self, rgb):
        y = rgb @ self.luma
        return np.stack(
            [
                np.gradient(y, axis=a) if y.shape[a] > 1 else np.zeros_like(y)
                for a in range(2)
            ],
            axis=-1,
        )

    def feedback(self, seen, amount):
        # Restore luminance contrast selectively where the target has structure.
        delta = seen - self.target
        y = delta @ self.luma
        detail = y - gaussian_filter(y, max(1.0, self.sigma * 1.4))
        gate = np.clip(12 * np.linalg.norm(self.edges, axis=2), 0, 1) * self.inside
        return delta + (amount * gate * detail)[:, :, None]

    def blur(self, rgb, weight):
        # Normalize the filter at the boundary so external margins do not affect the score.
        norm = gaussian_filter(weight, self.sigma, mode="constant")
        smoothed = gaussian_filter(rgb, (self.sigma, self.sigma, 0), mode="constant")
        return np.where(
            self.inside[:, :, None],
            smoothed / np.maximum(norm[:, :, None], 1e-9),
            self.paper,
        )

    def measure(self, surface):
        n = surface.s.SAMPLES
        key = surface.mask.shape
        if key not in self.valid:
            if not surface.samples_inside:
                raise ValueError(
                    "유효 영역이 없습니다. SIZE 또는 SAMPLES를 늘려 주세요."
                )
            self.valid[key] = resize_float(
                surface.valid.astype(np.float32) / (n * n), self.size
            )
        valid = self.valid[key]
        light = np.stack(
            [resize_float(v, self.size) for v in surface.summed.transpose(2, 0, 1)], 2
        )
        light = light / (65535 * n * n) - (1 - valid[:, :, None]) * self.paper
        seen = self.blur(light, valid)
        error = delta_e00(self.ref, lab(seen))
        e = error[self.inside]
        summary = {
            "mean": float(e.mean()),
            "median": float(np.median(e)),
            "p95": float(np.percentile(e, 95)),
        }
        summary["edge_mae"] = float(
            np.mean(np.abs(self.edges - self.gradient(seen))[self.inside])
        )
        return summary, seen, error
