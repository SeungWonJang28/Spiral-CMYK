"""Dispatch a final render without sharing draft state."""

from .plotter import export_svg
from .relief import export_relief
from .video import export_selected


def render(d, kind, progress=print):
    if kind == "mp4":
        export_selected(d, progress)
        return
    if kind not in ("3mf", "svg", "png", "html"):
        raise ValueError("Unknown export format")
    d.advance(d.frames)
    if kind == "html":
        from .proof import save_proof

        progress("HTML · analyzing local ink coverage")
        save_proof(d)
    if kind == "3mf":
        progress("3MF · building the four ribbons")
        export_relief(d, d.folder)
    if kind == "svg":
        progress("SVG · pen centerlines")
        d.folder.mkdir(parents=True, exist_ok=True)
        export_svg(d, d.folder / "centerlines.svg")
    progress("PNG · saving")
    d.save()
