"""Portable CMYK proof. All measurements come from the accepted render."""

import base64
import csv
import io
import json
from pathlib import Path

import numpy as np
from numba import njit
from PIL import Image, features

from . import filament
from .color_error import rgb_image
from .optimize import variant

WEB = Path(__file__).resolve().parent.parent / "studio"


@njit(cache=True, nogil=True)
def _histogram(mask, nx, ny):
    """Assign every in-frame sample to exactly one spatial bin and ink state."""
    height, width = mask.shape
    counts = np.zeros((ny, nx, 16), np.uint32)
    for i in range(ny):
        for j in range(nx):
            for y in range(i * height // ny, (i + 1) * height // ny):
                for x in range(j * width // nx, (j + 1) * width // nx):
                    state = mask[y, x]
                    if state != 255:
                        counts[i, j, state] += 1
    return counts


def _errors(values, nx, ny):
    # The observer grid is coarser than the stroke mask. Exclude the same
    # margin samples as the global ΔE00 score. -1 marks empty bins.
    h, w = values.shape
    y, x = np.indices((h, w))
    index = ((y + 0.5) * ny / h).astype(int) * nx + ((x + 0.5) * nx / w).astype(int)
    valid = np.isfinite(values)
    ids = index[valid]
    n = np.bincount(ids, minlength=nx * ny)
    total = np.bincount(ids, weights=values[valid], minlength=nx * ny)
    return (
        np.divide(total, n, out=np.full_like(total, -1.0), where=n > 0)
        .round(3)
        .tolist()
    )


def _preview(im, edge):
    im = im.copy()
    im.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    f = io.BytesIO()
    fmt = "webp" if features.check("webp") else "jpeg"
    im.save(f, format=fmt, quality=91, method=3)
    return f"data:image/{fmt};base64," + base64.b64encode(f.getvalue()).decode("ascii")


def light_study(d, field, info, reference=None):
    """Relight the selected plate without solving for new ribbon widths."""
    s = d.s
    results = []
    for step in range(8):
        angle = (s.FDM_LIGHT_AZIMUTH + 45 * step) % 360
        if step == 0 and reference is not None:
            appearance, perceived, metrics = reference
        else:
            probe = variant(s, FDM_LIGHT_AZIMUTH=angle)
            view = filament.proof(probe, field, info["optics"]["measured_stack"], 1800)
            perceived, metrics = filament.observe(
                d.source, probe, view, info["pitch_mm"]
            )
            appearance = rgb_image(view)
            del view
        results.append(
            {
                "azimuth": angle,
                "mean": round(metrics["mean"], 5),
                "p95": round(metrics["p95"], 5),
                "photo": _preview(appearance, 920),
                "eye": _preview(perceived, 320),
            }
        )
    return {
        "angles": results,
        "diameter": s.FDM_DIAMETER,
        "size": info.get("size_mm"),
        "tilt": s.FDM_LIGHT_ANGLE,
        "distance": s.FDM_DISTANCE_MM,
        "finish": s.FDM_FINISH,
        "thickness": s.BASE_MM + s.RELIEF_MM,
    }


def data(d, plate=None):
    if d.frame != d.frames:
        raise ValueError("Finish the drawing before exporting an ink proof.")
    sf = d.surface
    h, w = d.errors[0].shape
    nx, ny = (max(1, round(v * min(1.0, 144 / max(w, h)))) for v in (w, h))
    counts = _histogram(sf.mask, nx, ny)
    if not np.array_equal(counts.sum(axis=(0, 1)), sf.hist):
        raise ValueError("The ink tiles do not sum to the rendered area.")
    # The report intentionally omits paths, original files and file names.
    return {
        "nx": nx,
        "ny": ny,
        "frame": d.s.FRAME,
        "turns": round(float(d.turns), 2),
        "pitch": d.s.PITCH_MM,
        "width": sf.size[0],
        "height": sf.size[1],
        "area": 1 / sf.scale**2,
        "counts": counts.reshape(-1, 16).tolist(),
        "table": sf.table.tolist(),
        "errors": [_errors(e, nx, ny) for e in d.errors],
        "mean": [round(d.stats[k]["mean"], 3) for k in ("before", "after")],
        "art": _preview(sf.image(), 2200),
        "initial": _preview(d.proofs["before"], 2200),
        "target": _preview(d.proofs["target_view"], 700),
        "proof": _preview(d.proofs["after_view"], 700),
        "light": light_study(d, *plate) if plate is not None else None,
    }


def serialize(report):
    return json.dumps(
        report, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    ).replace("<", "\\u003c")


def document(payload=None):
    template = (WEB / "proof.html").read_text(encoding="utf8")
    if payload is None:
        return template.replace("<!--DATA-->", '<script src="portrait.js"></script>')
    template = template.replace(
        "<!--DATA-->", "<script>window.proofData=" + serialize(payload) + "</script>"
    )
    return template.replace('data-site="yes"', 'data-site="no"')


def save_proof(d, folder=None, plate=None):
    folder = Path(folder or d.folder)
    folder.mkdir(parents=True, exist_ok=True)
    report = data(d, plate)
    (folder / "proof.html").write_text(document(report), encoding="utf8")
    if plate is not None:
        with (folder / "lighting.csv").open("w", encoding="utf8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "azimuth_deg",
                    "light_tilt_deg",
                    "distance_mm",
                    "mean_delta_e00",
                    "p95_delta_e00",
                ]
            )
            for row in report["light"]["angles"]:
                writer.writerow(
                    [
                        row["azimuth"],
                        d.s.FDM_LIGHT_ANGLE,
                        d.s.FDM_DISTANCE_MM,
                        row["mean"],
                        row["p95"],
                    ]
                )
