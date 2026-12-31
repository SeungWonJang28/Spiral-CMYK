"""Four solid FDM ribbons with shared boundaries, plus a common backing disk."""

import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, gaussian_filter1d, map_coordinates

from . import filament, rectangle
from .color_error import rgb_image

NAMES = ("Cyan", "Magenta", "Yellow", "Black")
HEADER = '<?xml version="1.0" encoding="UTF-8"?>'
CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"


def disk(radius, height, steps=360):
    angle = np.arange(steps) * 2 * np.pi / steps
    xy = radius * np.column_stack([np.cos(angle), np.sin(angle)])
    pts = np.vstack([xy, [0.0, 0.0]])
    m = len(pts)
    v = np.vstack([np.c_[pts, np.zeros(m)], np.c_[pts, np.full(m, height)]])
    a = np.arange(steps)
    b = (a + 1) % steps
    center = np.full_like(a, steps)
    f = np.vstack(
        [
            np.c_[center, b, a],
            np.c_[center + m, a + m, b + m],
            np.c_[a, b, b + m],
            np.c_[a, b + m, a + m],
        ]
    )
    return v, f


def strip(inner, outer, z, h):
    # Each section has four vertices in cyclic order. Neighboring sections
    # share all four. End caps make the ribbon a closed, oriented volume.
    n = len(inner)
    v = np.empty((n, 4, 3))
    v[:, 0, :2] = v[:, 3, :2] = inner
    v[:, 1, :2] = v[:, 2, :2] = outer
    v[:, :2, 2] = z
    v[:, 2:, 2] = z + h
    a = np.arange(4 * (n - 1))
    b = (a // 4) * 4 + (a + 1) % 4
    # theta grows CCW. In radial/z coordinates the section normal is -theta.
    k = 4 * (n - 1)
    f = np.vstack(
        [
            np.c_[a, a + 4, b + 4],
            np.c_[a, b + 4, b],
            [[0, 1, 2], [0, 2, 3], [k, k + 2, k + 1], [k, k + 3, k + 2]],
        ]
    )
    return v.reshape(-1, 3), f


def surface_weights(d, diameter, pitch):
    """Downsample the actual 4-bit coverage, then filter at the FDM scale."""
    sf = d.surface
    n = sf.s.SAMPLES
    data = []
    channels, _ = sf.separations()
    fractions = np.arange(n * n + 1, dtype=np.float32) / (n * n)
    for counts in channels[:4]:
        a = fractions[counts]
        data.append(
            np.asarray(
                Image.fromarray(a).resize(
                    tuple(
                        np.maximum(
                            1, np.rint(640 * d.surface.dims / d.s.PAPER_MM).astype(int)
                        )
                    ),
                    Image.Resampling.BOX,
                )
            )
        )
    scale = 640 * (1 - 2 * d.s.MARGIN) / diameter
    ink = gaussian_filter(
        np.stack(data, axis=2), (scale * pitch * 0.21, scale * pitch * 0.21, 0)
    )
    return ink, scale


def fractions(ink, scale, x, y, minimum):
    cy, cx = (np.array(ink.shape[:2]) - 1) * 0.5
    coords = np.stack([cy - y * scale, cx + x * scale])
    a = np.stack(
        [
            map_coordinates(layer, coords, order=1, mode="nearest")
            for layer in ink.transpose(2, 0, 1)
        ],
        axis=-1,
    )
    # Filaments sit next to each other. No overlapping solids or transparent ink.
    a = np.maximum(a, 0.00001)
    return minimum + (1 - 4 * minimum) * a / a.sum(-1, keepdims=True)


def design(d, *, draft=False, proofs=None):
    s = d.s
    rect = rectangle.Rectangle(d) if s.FRAME == "full" else None
    D, bead = s.FDM_DIAMETER, s.NOZZLE_MM * 1.15
    pitch = max(s.PITCH_MM * D / s.PAPER_MM, bead * s.FDM_PITCH_FACTOR)
    if not (
        35 <= D <= 250
        and 0.15 <= s.NOZZLE_MM <= 0.8
        and 4.5 <= s.FDM_PITCH_FACTOR <= 16
        and 0.4 <= s.BASE_MM <= 5
        and 0.08 <= s.RELIEF_MM <= 2
        and 0 <= s.BASE_INK <= 3
    ):
        raise ValueError("Check diameter, nozzle, pitch, heights and base material.")
    r0 = pitch * 0.40
    radius = D / 2
    end = (radius - s.NOZZLE_MM - r0) / pitch - 1.0
    if rect:
        end = np.hypot(*rect.size) / (2 * pitch) + 1
    if end < 2:
        raise ValueError("Increase diameter or decrease pitch for at least two turns.")
    span = np.hypot(*rect.size) if rect else D
    segments = max(180, int(np.ceil(np.pi * span / max(0.3, s.NOZZLE_MM))))
    u = np.arange(int(end * segments) + 1) / segments
    theta = 2 * np.pi * u
    unit = np.c_[np.cos(theta), np.sin(theta)]
    r = r0 + pitch * u
    if not draft or not s.FDM_OPTICAL:
        ink, scale = surface_weights(d, D, pitch)
    model = filament.settings_data(s)
    measured = model["measured_stack"]
    original = u, unit, r

    def layout(ink, scale):
        u, unit, r = original
        xy = (r[:, None] + pitch / 2) * unit
        ratios = fractions(ink, scale, xy[:, 0], xy[:, 1], bead / pitch)
        ratios = gaussian_filter1d(ratios, 1.25, axis=0)
        # The input is already low-pass filtered. Use a common angular grid so
        # boundaries match exactly one revolution later, even after decimation.
        mesh_steps = max(240, int(np.ceil(np.pi * span / min(1.15, 0.30 * pitch))))
        if mesh_steps < segments:
            grid = np.arange(int(u[-1] * mesh_steps) + 1) / mesh_steps
            ratios = np.stack([np.interp(grid, u, v) for v in ratios.T], axis=1)
            u = grid
            unit = np.c_[np.cos(2 * np.pi * u), np.sin(2 * np.pi * u)]
            r = r0 + pitch * u
        limits = np.c_[r, r[:, None] + pitch * np.cumsum(ratios, axis=1)]
        limits[:, -1] = r + pitch
        return (ink, scale, u, limits, rect), unit

    if not draft or not s.FDM_OPTICAL:
        field, unit = layout(ink, scale)
    if s.FDM_OPTICAL:
        corrected = filament.optimize_field(
            d.source, s, pitch, bead / pitch, measured, draft
        )
        candidate, vectors = layout(*corrected)
        if not draft:
            for name, plan in [("coverage", field), ("optical", candidate)]:
                image = filament.proof(s, plan, measured, 1800)
                seen, model[name] = filament.observe(d.source, s, image, pitch)
                if proofs is not None:
                    proofs[name] = (rgb_image(image), seen, model[name])
        if draft or model["optical"]["mean"] < model["coverage"]["mean"]:
            field, unit = candidate, vectors
            model["selected"] = "optical"
        else:
            model["selected"] = "coverage"
    else:
        model["selected"] = "coverage"
    ink, scale, u, limits, rect = field
    model["nominal_area_fraction"] = dict(
        zip(
            NAMES,
            np.average(
                np.diff(limits, axis=1) / pitch,
                weights=limits[:, 0] + pitch / 2,
                axis=0,
            ).tolist(),
        )
    )
    parts = [("Backing", s.BASE_INK, *disk(radius, s.BASE_MM))]
    if rect:
        w, h = rect.size
        left = np.array([[-w / 2, -h / 2], [-w / 2, h / 2]])
        parts = [("Backing", s.BASE_INK, *strip(left, left + [w, 0], 0, s.BASE_MM))]
        if not draft:
            region = rect.region()
            areas = np.zeros(4)
            for j, name in enumerate(NAMES):
                mesh = rectangle.extrude(
                    region,
                    unit * limits[:, j, None],
                    unit * limits[:, j + 1, None],
                    s.BASE_MM,
                    s.RELIEF_MM,
                )
                if mesh:
                    v, f, areas[j] = mesh
                    parts.append((name, j, v, f))
            model["nominal_area_fraction"] = dict(
                zip(NAMES, (areas / (w * h)).tolist())
            )
    for j in range(0 if draft or rect else 4):
        parts.append(
            (
                NAMES[j],
                j,
                *strip(
                    unit * limits[:, j, None],
                    unit * limits[:, j + 1, None],
                    s.BASE_MM,
                    s.RELIEF_MM,
                ),
            )
        )
    info = {
        "diameter_mm": D,
        "base_mm": s.BASE_MM,
        "relief_mm": s.RELIEF_MM,
        "nozzle_mm": s.NOZZLE_MM,
        "pitch_mm": pitch,
        "turns": float(u[-1]),
        "min_radial_mm": bead,
        "colors": s.FILAMENT_COLORS,
        "optics": model,
        "backing": NAMES[s.BASE_INK],
    }
    if rect:
        info["size_mm"] = rect.size.tolist()
    return parts, info, field


def top_view(parts, info, field, size=1100):
    """Sample the solid cross-section for a labeled-as-simulated top view."""
    from PIL import ImageColor

    _, _, u, limits, rect = field
    colors = np.array([ImageColor.getrgb(c) for c in info["colors"]], np.uint8)
    a = (np.arange(size) + 0.5 - size / 2) * info["diameter_mm"] / (size * 0.96)
    out = np.full((size, size, 3), 249, np.uint8)
    for j in range(0, size, 64):
        x, y = a[None, :], -a[j : j + 64, None]
        r = np.hypot(x, y)
        angle = (np.arctan2(y, x) / (2 * np.pi)) % 1.0
        t = angle + np.floor((r - limits[0, 0]) / info["pitch_mm"] - angle)
        pix = out[j : j + 64]
        pix[rect.inside(x, y) if rect else r <= info["diameter_mm"] / 2] = colors[
            parts[0][1]
        ]
        valid = (t >= 0) & (t <= u[-1])
        if rect:
            valid &= rect.painted(x, y)
        idx = sum(
            (r[valid] > np.interp(t[valid], u, limits[:, k])).astype(int)
            for k in (1, 2, 3)
        )
        pix[valid] = colors[idx]
    return Image.fromarray(filament.crop(out, rect))


def package(parts, colors, dst, nozzle=0.4):
    """Core 3MF multipart model and Bambu Studio per-part filament hints."""
    types = (
        HEADER
        + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/><Default Extension="config" ContentType="application/octet-stream"/></Types>'
    )
    rels = (
        HEADER
        + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rId1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'
    )
    root = len(parts) + 1

    # Stream batches into the archive. Large plates can contain millions
    # of triangles, so never assemble a second, uncompressed XML document.
    def rows(template, data):
        for start in range(0, len(data), 4096):
            yield "\n".join(
                template % (x, y, z) for x, y, z in data[start : start + 4096].tolist()
            )

    meta = [
        HEADER,
        "<config>",
        f'<object id="{root}"><metadata key="name" value="Spiral CMYK"/><metadata key="extruder" value="1"/>',
    ]
    project = {
        "filament_colour": list(colors),
        "filament_ids": ["GFA00"] * 4,
        "filament_type": ["PLA"] * 4,
        "filament_settings_id": ["Bambu PLA Basic @BBL A1"] * 4,
        "filament_diameter": ["1.75"] * 4,
        "printer_settings_id": "Bambu Lab A1 0.4 nozzle",
        "print_settings_id": "0.20mm Standard @BBL A1",
        "printer_model": "Bambu Lab A1",
        "printer_variant": "0.4",
        "nozzle_diameter": ["0.4"],
        "curr_bed_type": "Textured PEI Plate",
        "wall_generator": "arachne",
        "enable_prime_tower": "1",
    }
    if len(parts[0][2]) > 8 and nozzle == 0.4 and np.ptp(parts[0][2][:, 0]) >= 200:
        project.update(
            wipe_tower_x=["4"],
            wipe_tower_y=["220"],
            prime_tower_width="30",
            prime_tower_brim_width="1",
        )
    if nozzle != 0.4:
        for key in (
            "printer_settings_id",
            "print_settings_id",
            "printer_model",
            "printer_variant",
            "nozzle_diameter",
        ):
            project.pop(key, None)
        project["filament_settings_id"] = ["Bambu PLA Basic"] * 4
    with ZipFile(dst, "w", compression=ZIP_DEFLATED, compresslevel=4) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", rels)
        with z.open("3D/3dmodel.model", "w") as stream:

            def write(line, last=False):
                stream.write(line.encode("utf8"))
                if not last:
                    stream.write(b"\n")

            def emit(lines):
                for line in lines:
                    write(line)

            head = [
                HEADER,
                f'<model unit="millimeter" xml:lang="en-US" xmlns="{CORE}" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">',
                '<metadata name="Application">Spiral CMYK</metadata><metadata name="BambuStudio:3mfVersion">1</metadata><resources>',
                '<basematerials id="100">',
            ]
            for name, color in zip(NAMES, colors):
                head.append(f'<base name="{name}" displaycolor="{color}"/>')
            head.append("</basematerials>")
            write("\n".join(head))
            for i, (name, c, v, f) in enumerate(parts, 1):
                write(
                    f'<object id="{i}" type="model" name="{name}" pid="100" pindex="{c}"><mesh><vertices>'
                )
                emit(rows('<vertex x="%.6f" y="%.6f" z="%.6f"/>', v))
                write("</vertices><triangles>")
                emit(rows('<triangle v1="%d" v2="%d" v3="%d"/>', f))
                write("</triangles></mesh></object>")
                meta.append(
                    f'<part id="{i}" subtype="normal_part"><metadata key="name" value="{name}"/><metadata key="extruder" value="{c + 1}"/><mesh_stat face_count="{len(f)}"/></part>'
                )
            write(f'<object id="{root}" type="model" name="Spiral CMYK"><components>')
            emit(f'<component objectid="{i}"/>' for i in range(1, root))
            write(
                f'</components></object></resources><build><item objectid="{root}" transform="1 0 0 0 1 0 0 0 1 128 128 0"/></build></model>',
                last=True,
            )
        meta.append(
            f'</object><plate><metadata key="plater_id" value="1"/><model_instance><metadata key="object_id" value="{root}"/><metadata key="instance_id" value="0"/><metadata key="identify_id" value="1"/></model_instance></plate></config>'
        )
        z.writestr("Metadata/model_settings.config", "\n".join(meta))
        z.writestr("Metadata/project_settings.config", json.dumps(project))


def calibration(s, folder):
    # Three rows of four 12 mm square swatches on a common backing.
    def box(x, y, w, h, z, thickness):
        inner = np.array([[x - w / 2, y - h / 2], [x - w / 2, y + h / 2]])
        return strip(inner, inner + [w, 0.0], z, thickness)

    blocks = [("Backing", s.BASE_INK, *box(0, 0, 62, 47, 0, s.BASE_MM))]
    for j in range(3):
        height = (j + 1) * s.FDM_LAYER_MM
        for k, label in enumerate(NAMES):
            blocks.append(
                (
                    f"{label} {height:.3f} mm",
                    k,
                    *box((k - 1.5) * 15, (j - 1) * 15, 12, 12, s.BASE_MM, height),
                )
            )
    package(blocks, s.FILAMENT_COLORS, folder / "swatches.3mf", s.NOZZLE_MM)


def export_relief(d, folder):
    d.advance(d.frames)
    proofs = {}
    parts, info, field = design(d, proofs=proofs)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    package(parts, info["colors"], folder / "spiral.3mf", d.s.NOZZLE_MM)
    if d.s.FDM_COMPARE:
        for mm in (1, 3):
            alt = mosaic(parts, info, field, mm)
            package(alt, info["colors"], folder / f"mosaic-{mm}mm.3mf", d.s.NOZZLE_MM)
    top_view(parts, info, field, 1800).save(folder / "layout.png")
    calibration(d.s, folder)
    if proofs:
        appearance, seen, score = proofs[info["optics"]["selected"]]
    else:
        image = filament.proof(d.s, field, info["optics"]["measured_stack"], 1800)
        appearance = rgb_image(image)
        seen, score = filament.observe(d.source, d.s, image, info["pitch_mm"])
    appearance.save(folder / "relief.png")
    seen.save(folder / "perceived.png")
    info["optics"]["final"] = score
    if d.s.FDM_LIGHT_STUDY:
        from .proof import save_proof

        save_proof(d, folder=folder, plate=(field, info, (appearance, seen, score)))
    (folder / "relief.json").write_text(json.dumps(info, indent=2), encoding="utf8")
    return info


def pixel_solid(grid, cell, z, h):
    """Make closed pixel solids. Remove shared faces between same-color cells."""
    points, faces = [], []
    # Each corner belongs to its local edge-connected set of adjacent cells.
    # Duplicating vertices at diagonal-only contacts avoids non-manifold edges.
    lookup = {}
    n = grid.shape[0]

    def vertex(x, y, t, cx, cy):
        key = (x, y, t)
        if (
            0 < x < n
            and 0 < y < n
            and not grid[cy, 2 * x - 1 - cx]
            and not grid[2 * y - 1 - cy, cx]
        ):
            key += (cx, cy)
        if key not in lookup:
            lookup[key] = len(points)
            points.append(((x - n / 2) * cell, (y - n / 2) * cell, z + t * h))
        return lookup[key]

    def quad(a, b, c, d):
        faces.extend(((a, b, c), (a, c, d)))

    for j, i in np.argwhere(grid).tolist():
        corners = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
        v = [vertex(x, y, t, i, j) for t in (0, 1) for x, y in corners]
        quad(*v[4:])
        quad(*v[:4][::-1])
        for k, (x, y) in enumerate(((i, j - 1), (i + 1, j), (i, j + 1), (i - 1, j))):
            if not (0 <= x < n and 0 <= y < n and grid[y, x]):
                l = (k + 1) % 4
                quad(v[k], v[l], v[l + 4], v[k + 4])
    return np.asarray(points), np.asarray(faces)


def mosaic(parts, info, field, cell):
    """Benchmark only. Ordered 8×8 halftone, same mixture, disk and heights."""
    ink, scale, u, limits, rect = field
    D, p = info["diameter_mm"], info["pitch_mm"]
    n = int(np.floor(D / cell))
    a = (np.arange(n) + 0.5 - n / 2) * cell
    x, y = np.meshgrid(a, a)
    phi = np.arctan2(y, x) / (2 * np.pi) % 1
    t = phi + np.floor((np.hypot(x, y) - limits[0, 0]) / p - phi)
    valid = (
        (t >= 0)
        & (t <= u[-1])
        & (np.hypot(abs(x) + cell / 2, abs(y) + cell / 2) < D / 2)
    )
    if rect:
        valid = (
            (t >= 0)
            & (t <= u[-1])
            & rect.painted(x, y)
            & rect.inside(abs(x) + cell / 2, abs(y) + cell / 2)
        )
    w = fractions(ink, scale, x, y, info["min_radial_mm"] / p)
    b = np.array([[0.0]])
    for _ in range(3):
        b = np.block([[4 * b, 4 * b + 2], [4 * b + 3, 4 * b + 1]])
    rank = np.tile((b + 0.5) / 64, (n // 8 + 1, n // 8 + 1))[:n, :n]
    indices = (w.cumsum(axis=-1) < rank[:, :, None]).sum(axis=-1)
    out = parts[:1]
    for j, name in enumerate(NAMES):
        selected = valid & (indices == j)
        if selected.any():
            out.append(
                (
                    name,
                    j,
                    *pixel_solid(selected, cell, info["base_mm"], info["relief_mm"]),
                )
            )
    return out
