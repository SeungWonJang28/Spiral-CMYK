"""SVG centerlines in millimeters for layer-by-layer pen plotting."""

import numpy as np


def export_svg(d, dest):
    w, h = d.surface.dims
    with dest.open("w", encoding="utf8") as f:
        f.write(
            f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" width="{w:.4f}mm" height="{h:.4f}mm" viewBox="0 0 {w:.4f} {h:.4f}">\n'
        )
        for number, c in enumerate(d.order, 1):
            name = "CMYK"[c]
            p = d.paths[c]
            f.write(
                f'<g id="{name}" inkscape:groupmode="layer" inkscape:label="{number}-{name}" stroke="{d.s.INKS[c]}" stroke-width="0.15" fill="none">\n'
            )
            x, y = p[:, 1] + w / 2, p[:, 2] + h / 2
            valid = (x >= 0) & (y >= 0) & (x <= w) & (y <= h) & (p[:, 3] > 0)
            if d.s.FRAME == "circle":
                valid &= np.hypot(x - w / 2, y - h / 2) <= w / 2
            breaks = np.flatnonzero(np.diff(np.r_[False, valid, False]))
            for a, b in breaks.reshape(-1, 2):
                if b - a > 1:
                    f.write(
                        '<path d="M'
                        + " ".join(f"{u:.4f},{v:.4f}" for u, v in zip(x[a:b], y[a:b]))
                        + '"/>\n'
                    )
            f.write("</g>\n")
        f.write("</svg>\n")
