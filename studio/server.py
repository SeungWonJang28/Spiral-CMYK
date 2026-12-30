"""Local-only editor. HTTP clients can select known sources, never arbitrary paths."""

import io
import json
import logging
import math
import mimetypes
import secrets
import shutil
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import settings as cfg
from PIL import Image
from spiral import Drawing, choose_image, variant
from spiral.geometry import FORMATS, load_source
from spiral.output import render
from spiral.proof import data, document

logger = logging.getLogger(__name__)
ASSETS = Path(__file__).parent
RANGES = {
    "FDM_OPACITY": (0.1, 3),
    "FDM_LIGHT_ANGLE": (0, 85),
    "FDM_VIEW_ANGLE": (0, 85),
    "FDM_VIEW_AZIMUTH": (0, 360),
    "FDM_LIGHT_AZIMUTH": (0, 360),
    "FDM_AMBIENT": (0, 1),
    "FDM_ANISOTROPY": (0, 0.9),
    "FDM_LAYER_MM": (0.05, 0.6),
    "FDM_SCATTER_MM": (0, 0.5),
    "FDM_DISTANCE_MM": (200, 6000),
    "FDM_DIAMETER": (35, 250),
    "NOZZLE_MM": (0.2, 0.8),
    "BASE_MM": (0.4, 5),
    "RELIEF_MM": (0.08, 2),
    "FDM_PITCH_FACTOR": (4.5, 16),
    "BASE_INK": (0, 3),
    "PITCH_MM": (0.35, 4),
    "PAPER_MM": (50, 320),
    "MARGIN": (0, 0.15),
    "TONE": (0.2, 1.4),
    "PRESSURE": (0.2, 1.8),
    "PAPER_ABSORPTION": (0, 1),
    "MIN_WIDTH_MM": (0, 0.3),
    "MAX_WIDTH_MM": (0.05, 2.5),
    "SPEED_MM_S": (5, 120),
    "PRINTER_DPI": (100, 2400),
    "DETAIL_WEIGHT": (0, 1),
    "ITERATIONS": (0, 16),
    "VIEW_SIGMA_MM": (0.1, 2),
    "SIZE": (512, 6144),
    "SAMPLES": (1, 8),
    "MOVIE_SIZE": (320, 3840),
    "SECONDS": (4, 180),
    "FPS": (12, 60),
    "ZOOM_START": (0.04, 0.6),
    "MOVIE_CRF": (10, 28),
}
FLAGS = [
    "EXPORT_BOTH",
    "FDM_OPTICAL",
    "FDM_LIGHT_STUDY",
    "FDM_COMPARE",
    "FOLLOW",
    "OPTIMIZE",
    "ALLOW_OVERPRINT",
    "NATIVE_SIZE",
    "AUTO_SAMPLE",
    "SAVE_PATHS",
]
CHOICES = {
    "FDM_FINISH": ["matte", "satin", "glossy"],
    "MOVIE_PRESET": ["veryfast", "medium", "slow"],
    "FRAME": ["circle", "full"],
    "LANES": ["adaptive", "fixed"],
    "DEVICE": ["pen", "printer", "ideal"],
    "PLAY_MODE": ["sequential", "simultaneous"],
}
DEFAULTS = {
    k: getattr(cfg, k)
    for k in [
        *RANGES,
        *FLAGS,
        *CHOICES,
        "COLOR_ORDER",
        "INKS",
        "PAPER",
        "FILAMENT_COLORS",
        "FDM_LIGHT",
    ]
}
INTS = {
    "BASE_INK",
    "FPS",
    "MOVIE_SIZE",
    "PRINTER_DPI",
    "ITERATIONS",
    "SIZE",
    "SAMPLES",
    "MOVIE_CRF",
}


def options(changes):
    for k, v in changes.items():
        if k in RANGES:
            low, high = RANGES[k]
            valid = type(v) in (float, int) and math.isfinite(v) and low <= v <= high
            if k in INTS:
                valid = valid and int(v) == v
                if valid:
                    changes[k] = int(v)
        elif k in FLAGS:
            valid = isinstance(v, bool)
        elif k in CHOICES:
            valid = v in CHOICES[k]
        elif k == "COLOR_ORDER":
            valid = isinstance(v, str) and sorted(v) == sorted("CMYK")
        elif k in ("PAPER", "INKS", "FILAMENT_COLORS", "FDM_LIGHT"):
            colors = [v] if k in ("PAPER", "FDM_LIGHT") else v
            valid = len(colors) == (1 if k in ("PAPER", "FDM_LIGHT") else 4) and all(
                len(c) == 7 and c.startswith("#") and int(c[1:], 16) >= 0
                for c in colors
            )
        else:
            valid = False
        if not valid:
            raise ValueError(f"Check {k}")
    s = variant(cfg, **changes)
    if (
        s.PAPER_MM**2 / (s.PITCH_MM * s.STEP_MM) * (1 if s.FRAME == "circle" else 2)
        > 1600000
    ):
        raise ValueError("Increase pitch or use a smaller paper size for this job.")
    if s.MIN_WIDTH_MM > min(s.PITCH_MM / 4, s.MAX_WIDTH_MM):
        raise ValueError("Minimum width must fit inside one lane (pitch / 4).")
    return s


def compressed(im, kind="PNG"):
    fp = io.BytesIO()
    if kind == "JPEG":
        im.save(fp, "JPEG", quality=94, subsampling=0)
    else:
        im.save(fp, "PNG", compress_level=2)
    return fp.getvalue()


class Studio:
    def __init__(self, uploads):
        self.uploads = Path(uploads)
        self.sources = {}
        (cfg.ROOT / "img").mkdir(exist_ok=True)
        for p in [
            *sorted((cfg.ROOT / "samples").glob("*.jpg")),
            *sorted((cfg.ROOT / "img").iterdir()),
        ]:
            if (
                p.is_file()
                and p.suffix.lower() in FORMATS
                and not p.name.startswith(".")
            ):
                self.register(p)
        self.initial = self.register(choose_image(cfg))
        self.lock = threading.Lock()
        self.draft = None
        self.plate_cache = {}
        self.ticket = ""
        self.job = {"state": "idle"}
        self.files = {}

    def register(self, path):
        for key, value in self.sources.items():
            if value == path:
                return key
        key = secrets.token_hex(8)
        self.sources[key] = path
        return key

    def upload(self, data, filename):
        name = Path(filename.replace("\\", "/")).name
        if Path(name).suffix.lower() not in FORMATS or len(name) > 200:
            raise ValueError("Choose a JPEG, PNG, TIFF, WebP or BMP image.")
        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > 65_000_000:
                raise ValueError("Images must be under 65 megapixels.")
            im.verify()
        dest = self.uploads / secrets.token_hex(8) / name
        dest.parent.mkdir()
        dest.write_bytes(data)
        return {"key": self.register(dest), "label": name}

    def preview(self, payload):
        s = options(payload["settings"])
        path = self.sources[payload["source"]]
        # The full renderer is used for export. Draft limits never alter settings.py.
        q = variant(
            s,
            SIZE=s.DRAFT_SIZE,
            SAMPLES=4,
            AUTO_SAMPLE=False,
            NATIVE_SIZE=False,
            SEARCH_SIZE=432,
            SEARCH_SAMPLES=4,
            METRIC_SIZE=320,
            STEP_MM=min(s.PITCH_MM * 0.45, max(0.16, s.STEP_MM)),
            ITERATIONS=min(s.DRAFT_STEPS, s.ITERATIONS),
        )
        with self.lock:
            d = Drawing(q, path, lambda msg: None, complete=True)
            self.plate_cache.clear()
            self.draft = d
            self.ticket = secrets.token_hex(6)
            total = d.surface.report(total_only=True)["total"]
            return {
                "ticket": self.ticket,
                "turns": d.turns,
                "frames": d.frames,
                "score": [d.stats[k]["mean"] for k in ("before", "after")],
                "coverage": total["channel_pct"],
                "overlap": total["overlap_pct"],
                "dimensions": d.surface.size,
                "source": d.quality["source_px"],
            }

    def inspect(self, ticket):
        with self.lock:
            if not self.draft or ticket != self.ticket:
                raise ValueError("Refresh the preview.")
            d = self.draft
            previous = d.frame
            try:
                d.advance(d.frames)
                report = data(d)
            finally:
                if previous != d.frame:
                    d.advance(previous)
        report["draft"] = True
        return document(report)

    def frame(self, args):
        with self.lock:
            if not self.draft or args.get("id") != self.ticket:
                raise ValueError("Refresh the preview.")
            d = self.draft
            if args.get("view") == "before":
                return d.proofs["before"], {}
            if args.get("view") == "proof":
                return d.proofs["after_view"], {}
            mode = args.get("mode", d.mode)
            order = args.get("order", d.s.COLOR_ORDER)
            follow = args.get("follow", "1") == "1"
            if sorted(order) != sorted("CMYK"):
                raise ValueError("Invalid CMYK order")
            if (mode, order, follow) != (d.mode, d.s.COLOR_ORDER, d.s.FOLLOW):
                d.set_mode(mode)
                d.s.COLOR_ORDER = order
                d.order = ["CMYK".index(c) for c in order]
                d.s.FOLLOW = follow
            d.advance(round(float(args.get("t", "1")) * d.frames))
            h = d.surface.hist
            cover = [
                round(
                    sum(int(h[m]) for m in range(16) if m & (1 << c)) * 100 / h.sum(), 2
                )
                for c in range(4)
            ]
            channel, prog = d.stage()
            info = {
                "X-Stage": channel,
                "X-Turn": str(round(prog * d.turns, 1)),
                "X-Coverage": ",".join(map(str, cover)),
            }
            if d.frame == d.frames:
                return d.surface.image(), info
            return d.preview(d.surface.size, follow), info

    def plate(self, payload):
        from types import SimpleNamespace

        from spiral.relief import design, filament, rgb_image, top_view

        s = options(payload["settings"])
        with self.lock:
            if not self.draft or payload.get("ticket") != self.ticket:
                raise ValueError("Refresh the preview.")
            # Keep only the latest plate. Distance and the selected view
            # change how we inspect it, without changing ribbon boundaries.
            source = self.draft.source
            params = {
                k: v
                for k, v in payload["settings"].items()
                if k not in ("FDM_DISTANCE_MM", "FDM_COMPARE", "FDM_LIGHT_STUDY")
            }
            key = (
                self.ticket,
                source.stat().st_mtime_ns,
                json.dumps(params, sort_keys=True),
            )
            cache = self.plate_cache
            if cache.get("key") != key:
                if not s.FDM_OPTICAL:
                    self.draft.advance(self.draft.frames)
                descriptor = SimpleNamespace(
                    s=s, surface=self.draft.surface, source=source
                )
                geometry = design(descriptor, draft=True)
                cache.clear()
                cache.update(key=key, geometry=geometry)
            parts, info, field = cache["geometry"]
            if payload.get("observation") == "flat":
                if "flat" not in cache:
                    cache["flat"] = top_view(parts, info, field, 900)
                return cache["flat"]
            if "lit" not in cache:
                cache["lit"] = filament.proof(
                    s, field, info["optics"]["measured_stack"], 900
                )
            if payload.get("observation") == "eye":
                if cache.get("distance") != s.FDM_DISTANCE_MM:
                    cache["eye"] = filament.observe(
                        source, s, cache["lit"], info["pitch_mm"]
                    )[0]
                    cache["distance"] = s.FDM_DISTANCE_MM
                return cache["eye"]
            if "reflected" not in cache:
                cache["reflected"] = rgb_image(cache["lit"])
            return cache["reflected"]

    def start_export(self, payload):
        s = options(payload["settings"])
        path = self.sources[payload["source"]]
        kind = payload["format"]
        if kind not in ("png", "mp4", "svg", "3mf", "html"):
            raise ValueError("Unknown export format")
        if s.SIZE * s.SAMPLES > 24576:
            raise ValueError(
                "Reduce the PNG size or sample count (maximum grid 24576)."
            )
        if s.NATIVE_SIZE:
            with Image.open(path) as source:
                long_edge = (min if s.FRAME == "circle" else max)(source.size)
            if max(s.SIZE, min(long_edge, s.NATIVE_LIMIT)) * s.SAMPLES > 24576:
                raise ValueError(
                    "Source matching exceeds the grid limit. Reduce samples or turn off source matching."
                )
        if kind == "3mf" and s.FRAME != "circle":
            raise ValueError("Choose Circle for a 3MF plate.")
        if kind == "mp4" and not shutil.which("ffmpeg"):
            raise ValueError("FFmpeg with libx264 is required for MP4.")
        with self.lock:
            if self.job["state"] == "running":
                raise ValueError("An export is already running.")
            self.job = {"state": "running", "message": "Preparing…"}

        def run():
            def progress(msg):
                self.job = {"state": "running", "message": msg}

            try:
                d = Drawing(s, path, progress, complete=kind != "mp4")
                # Each export gets a distinct folder, even after changing only paper.
                from datetime import datetime

                d.folder = d.folder / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
                render(d, kind, progress)
                links = {}
                for out in d.folder.iterdir():
                    if (
                        out.name
                        in ("spiral.png", "coverage.json", "relief.json", "paths.npz")
                        or out.name in ("relief.png", "layout.png", "perceived.png")
                        or out.suffix in (".mp4", ".3mf", ".svg", ".html", ".csv")
                    ):
                        key = secrets.token_hex(12)
                        self.files[key] = out
                        links[out.name] = key
                score = [d.stats[k]["mean"] for k in ("before", "after")]
                if kind == "3mf":
                    model = json.loads(
                        (d.folder / "relief.json").read_text(encoding="utf8")
                    )["optics"]
                    score = [
                        model[k]["mean"] for k in ("coverage", "final") if k in model
                    ]
                    d.quality["warnings"].extend(model["warnings"])
                self.job = {
                    "state": "done",
                    "folder": str(d.folder),
                    "links": links,
                    "quality": d.quality,
                    "score": score,
                    "kind": kind,
                }
            except Exception as exc:
                logger.exception("Unable to complete export")
                self.job = {"state": "error", "message": str(exc)}

        threading.Thread(target=run, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_proof(self, html):
        # Only documents generated by this process can use the proof viewer.
        nonce = secrets.token_urlsafe(24)
        policy = f"default-src 'none'; script-src 'nonce-{nonce}'; img-src data:; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
        body = html.replace("<script>", f'<script nonce="{nonce}">').encode()
        return self.send_data(body, "text/html; charset=utf-8", policy=policy)

    def send_data(self, body, mime="application/json", headers=None, policy=None):
        if mime == "application/json":
            body = json.dumps(body, ensure_ascii=False).encode()
        if isinstance(body, Path):
            length = body.stat().st_size
        else:
            length = len(body)
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            policy
            or "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
        )
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if isinstance(body, Path):
            with body.open("rb") as src:
                shutil.copyfileobj(src, self.wfile)
        else:
            self.wfile.write(body)

    def do_GET(self):
        app = self.server.app
        url = urlsplit(self.path)
        if url.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if (
            self.headers.get("Host") != self.server.address
            or not url.path.startswith(self.server.prefix)
            or self.headers.get("Origin", "http://" + self.server.address)
            != "http://" + self.server.address
        ):
            self.send_error(403)
            return
        action = url.path[len(self.server.prefix) :]
        args = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if self.command == "POST":
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > 64 * 1024**2:
                    raise ValueError("Invalid upload size. Limit 64 MiB.")
                body = self.rfile.read(length)
                if action == "upload":
                    return self.send_data(app.upload(body, args["name"]))
                payload = json.loads(body)
                if action == "preview":
                    return self.send_data(app.preview(payload))
                if action == "plate":
                    return self.send_data(compressed(app.plate(payload)), "image/png")
                if action == "export":
                    app.start_export(payload)
                    return self.send_data(app.job)
            elif action in ("", "style.css", "app.js"):
                f = ASSETS / (action or "index.html")
                return self.send_data(
                    f, mimetypes.guess_type(str(f))[0] + "; charset=utf-8"
                )
            elif action == "config":
                return self.send_data(
                    {
                        "settings": DEFAULTS,
                        "nativeLimit": cfg.NATIVE_LIMIT,
                        "autoplay": cfg.AUTOPLAY,
                        "sources": {k: v.name for k, v in app.sources.items()},
                        "initial": app.initial,
                    }
                )
            elif action == "source":
                im = load_source(
                    app.sources[args["key"]],
                    variant(
                        cfg,
                        SIZE=1200,
                        NATIVE_SIZE=False,
                        FRAME="circle" if args.get("crop") == "circle" else "full",
                    ),
                )
                return self.send_data(compressed(im, "JPEG"), "image/jpeg")
            elif action == "frame":
                im, info = app.frame(args)
                jpeg = float(args.get("t", 1)) < 1 and args.get("view") == "art"
                return self.send_data(
                    compressed(im, "JPEG" if jpeg else "PNG"),
                    "image/jpeg" if jpeg else "image/png",
                    info,
                )
            elif action == "inspect":
                return self.send_proof(app.inspect(args.get("id")))
            elif action == "report":
                path = app.files[args["key"]]
                if path.name != "proof.html":
                    return self.send_error(404)
                return self.send_proof(path.read_text(encoding="utf8"))
            elif action == "job":
                return self.send_data(app.job)
            elif action == "file":
                path = app.files[args["key"]]
                return self.send_data(
                    path,
                    "application/octet-stream",
                    {"Content-Disposition": 'attachment; filename="' + path.name + '"'},
                )
            self.send_error(404)
        except (ConnectionResetError, BrokenPipeError):
            pass
        except (ValueError, KeyError, OSError) as exc:
            self.send_data({"error": str(exc)})
        except Exception:
            logger.exception("Studio request failed")
            self.send_data({"error": "Unexpected error. Check the studio console."})

    do_POST = do_GET


def serve(open_browser=True):
    with (
        tempfile.TemporaryDirectory(prefix="spiral-") as tmp,
        ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server,
    ):
        server.address = "127.0.0.1:" + str(server.server_port)
        server.prefix = "/" + secrets.token_urlsafe(24) + "/"
        server.app = Studio(tmp)
        url = "http://" + server.address + server.prefix
        print("CMYK Spiral Art   Ctrl+C to stop\n" + url, flush=True)
        if open_browser:
            threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
