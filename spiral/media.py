"""Adjustable dry footprint model. All lengths are full widths unless noted."""

import numpy as np
from PIL import ImageColor

from .geometry import linear


def validate_media(s):
    if not (
        0 < s.ZOOM_START <= 1 and 0 <= s.ZOOM_RESET < 0.5 and 0 <= s.DETAIL_WEIGHT <= 1
    ):
        raise ValueError("Zoom or detail setting out of range")
    if s.MOVIE_PRESET not in ("veryfast", "medium", "slow"):
        raise ValueError("MOVIE_PRESET must be veryfast, medium or slow.")
    if s.DEVICE not in ("ideal", "pen", "printer"):
        raise ValueError("DEVICE는 ideal, pen, printer 중 하나입니다.")
    if s.PLAY_MODE not in ("simultaneous", "sequential") or sorted(
        s.COLOR_ORDER
    ) != sorted("CMYK"):
        raise ValueError("재생 모드 또는 COLOR_ORDER 오류. CMYK를 한 번씩 넣어 주세요.")
    if not (
        0 <= s.PAPER_ABSORPTION <= 1
        and 0 <= s.DENSITY_LOSS < 1
        and 0 <= s.MARGIN < 0.40
        and 0 < s.RESERVE <= 0.25
        and s.OVERPRINT_LIMIT >= 1
        and s.PRINTER_DPI > 0
        and s.SPEED_MM_S > 0
        and s.CENTER_TURNS > 0
        and s.VIEW_SIGMA_MM > 0
        and 0 <= s.LANE_RATE <= 1
        and 0 < s.WIDTH_RATE <= 2
        and s.ITERATIONS >= 0
        and s.SMOOTH_MM >= 0
        and s.SEARCH_SIZE >= 64
        and 1 <= s.SEARCH_SAMPLES <= 12
        and len(s.INKS) == 4
        and 0 <= s.MOVIE_CRF <= 51
    ):
        raise ValueError("종이, 도구, 여백 또는 최적화 설정 범위를 확인하세요.")
    for name in ("BLEED_MM", "DOT_GAIN_MM", "NIB_SCALE", "PRESSURE_EXPONENT"):
        a = np.asarray(getattr(s, name))
        if (
            a.shape != (4,)
            or not np.isfinite(a).all()
            or a.min() < 0
            or (name in ("NIB_SCALE", "PRESSURE_EXPONENT") and a.min() == 0)
        ):
            raise ValueError(f"{name}에는 C M Y K 값 네 개가 필요합니다.")


def footprint(command, s):
    """Return pressure/drive, pre-bleed width, and final dry width for N×4 points."""
    low, high = s.MIN_WIDTH_MM, s.MAX_WIDTH_MM
    w = np.clip(command, low, high)
    drive = (w - low) / (high - low) if high > low else np.zeros_like(w)
    if s.DEVICE == "ideal":
        return drive, w, w
    if s.DEVICE == "printer":
        unit = 25.4 / s.PRINTER_DPI
        contact = np.where(w > 0, np.maximum(1, np.rint(w / unit)) * unit, 0.0)
        gain = s.PAPER_ABSORPTION * np.array(s.DOT_GAIN_MM)
    else:
        contact = np.array(s.NIB_SCALE) * (
            low + (high - low) * drive ** np.array(s.PRESSURE_EXPONENT)
        )
        # Saturating term gives zero bleed when contact vanishes.
        gain = (
            np.array(s.BLEED_MM)
            * s.PAPER_ABSORPTION
            * np.sqrt(30 / s.SPEED_MM_S)
            * (0.25 + 0.75 * np.sqrt(drive))
            * (1 - np.exp(-contact / 0.025))
        )
    dry = np.where(contact > 0, contact + 2 * gain, 0.0)
    return drive, contact, dry


def ink_table(s):
    def color(code):
        return linear(np.array(ImageColor.getrgb(code), float) / 255.0)

    paper = color(s.PAPER)
    absorption = 0.0 if s.DEVICE == "ideal" else s.PAPER_ABSORPTION
    inks = np.array([color(c) for c in s.INKS]) ** (1.0 - s.DENSITY_LOSS * absorption)
    lut = np.tile(paper, (16, 1))
    for m in range(16):
        for j in range(4):
            if m & (1 << j):
                lut[m] *= inks[j]
    for name, code in s.STATE_COLORS.items():
        if not name or not set(name) <= set("CMYK") or len(set(name)) != len(name):
            raise ValueError("STATE_COLORS에는 CMYK 글자로 된 잉크 조합을 지정하세요.")
        lut[sum(1 << "CMYK".index(c) for c in name)] = color(code)
    return np.rint(lut * 65535).astype(np.int32)
