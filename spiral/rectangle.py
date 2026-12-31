"""Clip the FDM color layer to the photograph before extrusion."""

import numpy as np
from PIL import Image

from .geometry import load_source


class Rectangle:
    def __init__(self, d):
        s = d.s
        im = load_source(d.source, s)
        dims = np.array(im.info["source_size"])
        self.size = dims * s.FDM_DIAMETER / max(dims)
        if min(self.size) < s.NOZZLE_MM * 4:
            raise ValueError("Image is too narrow for this nozzle.")
        im.thumbnail(
            tuple(np.maximum(1, np.rint(self.size / s.NOZZLE_MM).astype(int))),
            Image.Resampling.BOX,
        )
        self.blank = np.asarray(im).min(axis=2) == 255

    def inside(self, x, y):
        return (abs(x) <= self.size[0] / 2) & (abs(y) <= self.size[1] / 2)

    def painted(self, x, y):
        w, h = self.size
        ny, nx = self.blank.shape
        return (
            self.inside(x, y)
            & ~self.blank[
                np.clip(((0.5 - y / h) * ny).astype(int), 0, ny - 1),
                np.clip(((0.5 + x / w) * nx).astype(int), 0, nx - 1),
            ]
        )

    def region(self):
        import shapely as sh

        w, h = self.size
        frame = sh.box(-w / 2, -h / 2, w / 2, h / 2)
        if not self.blank.any():
            return frame
        ny, nx = self.blank.shape
        rows, cols = np.where(np.diff(np.pad(self.blank, ((0, 0), (1, 1))), axis=1))
        y = h * (0.5 - rows[::2] / ny)
        holes = sh.box(
            w * (cols[::2] / nx - 0.5), y - h / ny, w * (cols[1::2] / nx - 0.5), y
        )
        return sh.difference(
            frame, sh.union_all(holes, grid_size=0.00001), grid_size=0.00001
        )


def extrude(region, inner, outer, z, h):
    """Extrude each disconnected piece separately. Interior triangle edges cancel."""
    import shapely as sh

    # Triangulating a long winding outline in one pass scales poorly.
    # Split along shared radial edges, then weld BEFORE adding walls.
    chunks = []
    area = 0.0
    for start in range(0, len(inner) - 1, 128):
        segment = slice(start, start + 129)
        ribbon = sh.Polygon(np.vstack((outer[segment], inner[segment][::-1])))
        if not sh.intersects(region, ribbon):
            continue
        piece = sh.intersection(ribbon, region, grid_size=0.00001)
        if piece.area <= 0:
            continue
        triangles = sh.get_parts(sh.constrained_delaunay_triangles(piece))
        chunks.append(
            sh.get_coordinates(sh.orient_polygons(triangles)).reshape(-1, 4, 2)[:, :3]
        )
        area += piece.area
    if not chunks:
        return None
    xy = np.vstack(chunks)
    pts, idx = np.unique(xy.reshape(-1, 2), axis=0, return_inverse=True)
    top = idx.reshape(-1, 3)
    edges = np.vstack([top[:, [i, (i + 1) % 3]] for i in range(3)])
    _, first, counts = np.unique(
        np.sort(edges, axis=1), axis=0, return_index=True, return_counts=True
    )
    a, b = edges[first[counts == 1]].T
    n = len(pts)

    if counts.max() > 2:
        raise ValueError("Non-manifold ribbon. Adjust plate size or pitch.")
    vertices = np.vstack([np.c_[pts, np.full(n, z)], np.c_[pts, np.full(n, z + h)]])
    faces = np.vstack(
        [top[:, ::-1], top + n, np.c_[a, b, b + n], np.c_[a, b + n, a + n]]
    )
    return vertices, faces, area
