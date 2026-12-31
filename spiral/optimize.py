"""Inverse design from actual mask feedback, with a full-resolution acceptance test."""

from types import SimpleNamespace

import numpy as np
from numba import njit
from scipy.ndimage import gaussian_filter1d

from .color_error import Observer, rgb_image
from .geometry import TAU, allocation, common_cells, interpolate, target_cells
from .media import footprint


def variant(s, **kwargs):
    data = {k: v for k, v in vars(s).items() if k.isupper()}
    data.update(kwargs)
    return SimpleNamespace(**data)


@njit(cache=True, nogil=True)
def correction(mask, table, scale, xy, radius, width, residual, pitch):
    """Local linearization. Probe what is under both edges of each stroke.

    J is the incremental absorption of each ink with other inks held fixed.
    D measures the asymmetry between moving the outer and the inner edge.
    A small box-constrained least squares solve yields 4 dry-width increments.
    """
    H, W = mask.shape
    dw = np.zeros_like(width)
    shift = np.zeros_like(width)
    J = np.empty((4, 3))
    D = np.empty((4, 3))
    e = np.empty(3)
    for i in range(len(width)):
        for k in range(3):
            e[k] = residual[i, k]
        for c in range(4):
            bit = 1 << c
            for k in range(3):
                J[c, k] = 0.0
                D[c, k] = 0.0
            for sign in (-1.0, 1.0):
                r = (radius[i, c] + sign * width[i, c] * 0.5) * scale
                x = int(W * 0.5 + xy[i, 0] * r)
                y = int(H * 0.5 + xy[i, 1] * r)
                state = 0
                if 0 <= x < W and 0 <= y < H and mask[y, x] != 255:
                    state = mask[y, x] & ~bit
                for k in range(3):
                    absorption = table[state, k] - table[state | bit, k]
                    # Blend with isolated contrast for nearly occluded strokes.
                    J[c, k] += 0.5 * (
                        0.8 * absorption + 0.2 * (table[0, k] - table[bit, k])
                    )
                    D[c, k] += sign * absorption
        # Coordinate descent for ||e-Jᵀdw||² + ridge*||dw||².
        for sweep in range(4):
            for j in range(4):
                c = (j + 3) % 4
                num, den = -0.12 * dw[i, c], 0.12
                for k in range(3):
                    num += e[k] * J[c, k]
                    den += J[c, k] ** 2
                prev = dw[i, c]
                dw[i, c] = max(-width[i, c] / pitch, min(1.0, prev + num / den))
                for k in range(3):
                    e[k] -= J[c, k] * (dw[i, c] - prev)
        for c in range(4):
            for k in range(3):
                shift[i, c] += D[c, k] * residual[i, k]
    return dw, shift


class Plan:
    """Controls are nominal contact widths and four ordered lane fractions."""

    def __init__(self, im, s):
        self.s = s
        self.blank = np.asarray(im).min(axis=2) == 255 if s.FRAME == "full" else None
        size = im.info["source_size"]
        self.dims = np.array(size) * s.PAPER_MM / max(size)
        p = s.PITCH_MM
        self.end = (
            s.PAPER_MM / (2 * p)
            if s.FRAME == "circle"
            else np.hypot(*self.dims) / (2 * p) + 1
        )
        u = self.u = common_cells(s, self.end)
        self.xy = np.column_stack((np.cos(TAU * u), -np.sin(TAU * u)))
        self.cuts = [
            slice(
                np.searchsorted(u, -c / 4),
                np.searchsorted(u, self.end - c / 4, "right"),
            )
            for c in range(4)
        ]
        rgb = target_cells(im, u, s)
        w, lanes = allocation(np.clip(rgb, 0, 1) ** s.TONE, u, s)
        self.initial = w, lanes
        f = np.clip(u[:, None] / s.CENTER_TURNS, 0.0, 1.0)
        self.fade = f * f * (3.0 - 2 * f)
        self.reserve = max(s.RESERVE, s.MIN_WIDTH_MM / p)
        # Inverse response lookup converts a proposed dry width back to a
        # pressure command. Quantized printer commands are rounded in footprint.
        self.steps = np.linspace(s.MIN_WIDTH_MM, s.MAX_WIDTH_MM, 1025)
        self.response = footprint(np.tile(self.steps[:, None], (1, 4)), s)[2]

    def build(self, controls, details=False):
        s, p = self.s, self.s.PITCH_MM
        w, lanes = controls
        offsets = -0.125 + np.cumsum(lanes, axis=1) - lanes / 2
        radius = p * (self.u[:, None] + offsets)
        factor = np.maximum(0, radius / np.hypot(radius, p / TAU))
        command = np.clip(w * factor, s.MIN_WIDTH_MM, s.MAX_WIDTH_MM)
        drive, contact, dry = footprint(command, s)
        paths = []
        for c, sl in enumerate(self.cuts):
            data = [self.u[sl] + c / 4, self.xy[sl] * radius[sl, c, None], dry[sl, c]]
            if details:
                data.extend(
                    (drive[sl, c], contact[sl, c], p * lanes[sl, c], command[sl, c])
                )
            path = np.column_stack(data)
            if self.blank is not None:
                h, w = self.blank.shape
                xy = path[:, 1:3] / self.dims + 0.5
                skip = (np.abs(xy - 0.5) > 0.5).any(axis=1) | self.blank[
                    np.clip((xy[:, 1] * h).astype(int), 0, h - 1),
                    np.clip((xy[:, 0] * w).astype(int), 0, w - 1),
                ]
                path[skip, 3:7] = 0
                if details:
                    path[skip, 7] = 0
            paths.append(path)
        return paths, radius, dry

    def update(self, controls, surface, obs, seen, radius, dry, step):
        s, p = self.s, self.s.PITCH_MM
        w, lanes = controls
        if not hasattr(self, "feedback_coords"):
            xyz = self.xy * (np.maximum(0.0, self.u + 0.375) * p * obs.scale)[:, None]
            self.feedback_coords = (xyz + (np.array(obs.size) - 1) * 0.5).T
        x, y = self.feedback_coords
        e = interpolate(obs.feedback(seen, s.DETAIL_WEIGHT), x, y)
        dw, shift = correction(
            surface.mask,
            surface.table / 65535.0,
            surface.scale,
            self.xy,
            radius,
            dry,
            e,
            p,
        )
        sigma = s.SMOOTH_MM / s.STEP_MM

        def smooth(a):
            return (
                gaussian_filter1d(a, sigma, axis=0, mode="nearest") if sigma > 0 else a
            )

        # Damped projected step. Lane mass follows desired area and the
        # signed difference of the two measured edge contrasts.
        goal = np.clip(
            dry + p * s.WIDTH_RATE * step * smooth(dw), 0, p * s.OVERPRINT_LIMIT
        )
        if s.LANES == "adaptive" and s.LANE_RATE > 0:
            weights = goal / p
            weights += np.maximum(0, 1 - weights.sum(1, keepdims=True)) / 4
            weights /= weights.sum(1, keepdims=True)
            # Moving a shared boundary changes both adjacent centers.
            move = np.clip(0.12 * smooth(shift[:, :-1] + shift[:, 1:]), -0.06, 0.06)
            weights[:, :-1] += move
            weights[:, 1:] -= move
            weights = np.maximum(0.0, weights)
            weights /= weights.sum(1, keepdims=True)
            desired = self.reserve + (1 - 4 * self.reserve) * weights
            desired = 0.25 + self.fade * (desired - 0.25)
            lanes = lanes + s.LANE_RATE * min(1.0, step) * (desired - lanes)
        command = np.empty_like(w)
        for c in range(4):
            command[:, c] = np.interp(goal[:, c], self.response[:, c], self.steps)
        # Correct only where a full common cell exists, keep the origin pinned.
        factor = np.maximum(0, radius / np.hypot(radius, p / TAU))
        w = w + self.fade * (command / np.maximum(0.5, factor) - w)
        w = np.clip(w, 0, lanes * p * (s.OVERPRINT_LIMIT if s.ALLOW_OVERPRINT else 1.0))
        return w, lanes


def solve(im, s, progress, complete=False):
    from .raster import Surface

    plan = Plan(im, s)
    dims = plan.dims
    size = tuple(max(1, round(s.SIZE * d / s.PAPER_MM)) for d in dims)
    obs = Observer(im, dims, s)
    stats = {
        "metric": "CIEDE2000 D65",
        "sigma_mm": s.VIEW_SIGMA_MM,
        "grid_px": obs.size,
        "search": [],
        "selected_iteration": 0,
    }
    best = plan.initial
    best_index = 0
    if s.OPTIMIZE and s.ITERATIONS:
        q = variant(
            s, SIZE=min(s.SEARCH_SIZE, s.SIZE), SAMPLES=min(s.SAMPLES, s.SEARCH_SAMPLES)
        )
        small = Surface(
            tuple(max(1, round(q.SIZE * d / q.PAPER_MM)) for d in dims), dims, q
        )
        trial, score, step = best, np.inf, 1.0
        last = None
        for i in range(s.ITERATIONS + 1):
            paths, radius, dry = plan.build(trial)
            small.compose(paths)
            summary, seen, _ = obs.measure(small)
            value = summary["mean"] + 100 * s.DETAIL_WEIGHT * summary["edge_mae"]
            improved = value < score - 1.0e-5
            stats["search"].append(
                dict(iteration=i, accepted=bool(improved), **summary)
            )
            progress(
                f"역최적화 {i}/{s.ITERATIONS}   ·   탐색 ΔE00 {summary['mean']:.3f}"
            )
            if improved:
                best, score, best_index = trial, value, i
                if i == s.ITERATIONS:
                    break
                # Keep only the accepted direction, shorten rejected steps.
                trial = plan.update(best, small, obs, seen, radius, dry, step)
                last = tuple(b - a for a, b in zip(best, trial))
            else:
                step *= 0.5
                last = tuple(v * 0.5 for v in last)
                trial = tuple(a + v for a, v in zip(best, last))
            if step < 0.06:
                break
        del small, trial, paths, radius, dry, last
    final = Surface(size, dims, s)

    def evaluate(ctrl, details=True):
        paths = plan.build(ctrl, details=details)[0]
        final.compose(paths)
        metric, seen, errors = obs.measure(final)
        return (
            paths,
            metric,
            seen,
            np.where(obs.inside, errors, np.nan).astype(np.float32),
        )

    progress("출력 해상도에서 초기 점유율과 색차 계산 중")
    paths, before, seen, initial_error = evaluate(plan.initial, details=not best_index)
    final_error = initial_error
    proofs = {
        "before": final.image(),
        "target_view": rgb_image(obs.target),
        "before_view": rgb_image(seen),
    }
    stats["before"] = before
    stats["before_coverage"] = final.report(total_only=True)["total"]
    original = paths
    if best_index:
        progress("최종 선폭과 레인 배치 재검증 중")
        candidate, after, seen2, candidate_error = evaluate(best)
        stats["candidate"] = after
        if after["mean"] < before["mean"] and (
            not s.DETAIL_WEIGHT or after["edge_mae"] <= before["edge_mae"] * 1.03
        ):
            paths, seen, final_error = candidate, seen2, candidate_error
            stats["selected_iteration"] = best_index
        else:
            # The baseline only carried geometry during the comparison.
            paths = plan.build(plan.initial, details=True)[0]
    stats["after"] = stats.get("candidate") if stats["selected_iteration"] else before
    stats["width_change_mm"] = {
        k: float(np.mean(abs(a[:, 3] - b[:, 3])))
        for k, a, b in zip("CMYK", original, paths)
    }
    stats["center_shift_mm"] = {
        k: float(np.mean(np.linalg.norm(a[:, 1:3] - b[:, 1:3], axis=1)))
        for k, a, b in zip("CMYK", original, paths)
    }
    proofs["after_view"] = rgb_image(seen)
    # A still can reuse the verification raster. Replay the initial paths only
    # if the full-resolution candidate failed the acceptance criteria.
    rejected = best_index and not stats["selected_iteration"]
    if not complete:
        final.clear()
    elif rejected:
        final.compose(paths)
    progress(f"검증 ΔE00   {before['mean']:.3f} → {stats['after']['mean']:.3f}")
    return paths, final, stats, proofs, (initial_error, final_error)
