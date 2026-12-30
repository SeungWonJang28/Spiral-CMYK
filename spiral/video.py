"""Stream a spiral drawing to a silent H.264 movie."""

import shutil
import subprocess
import tempfile
from pathlib import Path

from .quality import camera_pixels


def export(d, save_stills=True, progress=print):
    s = d.s
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError(
            "동영상 저장에는 FFmpeg가 필요합니다. PNG와 면적표는 main.py에서 생성됩니다."
        )
    d.folder.mkdir(parents=True, exist_ok=True)
    name = "simultaneous" if d.mode == "simultaneous" else "sequential_" + s.COLOR_ORDER
    dst = d.folder / (name + ".mp4")
    dims = tuple(
        max(2, 2 * round(s.MOVIE_SIZE * n / max(d.surface.size) / 2))
        for n in d.surface.size
    )
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{dims[0]}x{dims[1]}",
        "-r",
        str(s.FPS),
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        str(s.MOVIE_CRF),
        "-preset",
        s.MOVIE_PRESET,
        "-movflags",
        "+faststart",
    ]
    # A failed encode must not replace a previous render or leave a partial file.
    with tempfile.TemporaryDirectory(dir=d.folder) as temp:
        tmp = Path(temp) / dst.name
        try:
            with subprocess.Popen([*cmd, str(tmp)], stdin=subprocess.PIPE) as proc:
                for i in range(d.frames + 1):
                    d.advance(i)
                    pixels = camera_pixels(d, dims, s.FOLLOW)
                    repeat = (
                        2 * s.FPS
                        if i == d.frames
                        else max(1, s.FPS // 2)
                        if i == 0
                        else 1
                    )
                    for _ in range(repeat):
                        proc.stdin.write(memoryview(pixels).cast("B"))
                    if i % max(1, s.FPS // 2) == 0:
                        progress(f"MP4 · {100 * i / d.frames:.0f}%")
                proc.stdin.close()
                if proc.wait():
                    raise RuntimeError("FFmpeg 인코딩 실패")
        except BrokenPipeError as exc:
            raise RuntimeError(
                "FFmpeg 인코딩이 중단됐습니다. libx264 지원과 저장 공간을 확인하세요."
            ) from exc
        tmp.replace(dst)
    if save_stills:
        d.save()
    progress(str(dst))
    return dst


def export_selected(d, progress=print):
    first = d.mode
    export(d, progress=progress)
    if d.s.EXPORT_BOTH:
        d.set_mode("sequential" if first == "simultaneous" else "simultaneous")
        export(d, save_stills=False, progress=progress)
        d.set_mode(first)
