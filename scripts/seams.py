import numpy as np
import sys
from PIL import Image
from photo_config import QUALITY


def edge_samples(ref, left, right, step):
    # Count by row, then map uniformly spaced ranks to columns in selected rows.
    h = len(ref)
    col = slice(left, right, step)
    prev = slice(left-1, right-1, step)
    def edges(y, end):
        mid = ref[y:end, col]
        dx = abs(ref[y:end, left+1:right+1:step] - ref[y:end, prev])
        dy = abs(ref[y+1:end+1, col] - ref[y-1:end-1, col])
        sx = abs(mid - ref[y:end, prev])
        sy = abs(mid - ref[y-1:end-1, col])
        return ((dx+dy >= 12) | (sx >= 12) | (sy >= 12),
                max(dx.max(), sx.max()) >= 12, max(dy.max(), sy.max()) >= 12)

    counts = np.zeros(h, dtype=np.int64)
    rx = ry = False
    for y in range(1, h-1, 128):
        end = min(y+128, h-1)
        mask, horizontal, vertical = edges(y, end)
        counts[y:end] = np.count_nonzero(mask, axis=1)
        rx |= horizontal
        ry |= vertical
    stops = counts.cumsum()
    total = stops[-1]
    if total < 16:
        return None, rx, ry
    ranks = np.linspace(0, total-1, min(2048, total), dtype=int)
    rows = stops.searchsorted(ranks, side="right")
    cols = np.empty_like(rows)
    for y in range(1, h-1, 128):
        end = min(y+128, h-1)
        lo, hi = rows.searchsorted([y, end])
        if hi > lo:
            mask = edges(y, end)[0]
            indices = np.flatnonzero(mask)[ranks[lo:hi] - stops[y-1]]
            cols[lo:hi] = left + (indices % mask.shape[1]) * step
    return (rows, cols), rx, ry


def check_alignment(ref, patch, parser, vertical=False):
    if vertical:
        ref, patch = ref.T, patch.T
    if np.array_equal(ref, patch):
        print("alignment_mae=0.000 identical channel")
        if np.ptp(ref) < 12:
            print("manual review: low texture", file=sys.stderr)
        return
    error = np.abs(ref - patch).mean()
    print(f"alignment_mae={error:.3f}")
    if error > QUALITY["max_alignment_mae"]:
        parser.error("generated centre differs too much; manual review: align before merge")
    h, w = ref.shape
    band = min(32, w)
    # Sample edges in each region separately so blank sky cannot dilute a shift.
    regions = [("global", 0, w), ("left", 0, band), ("right", w - band, w)]
    print(
        "manual review: check scale, repeating texture and shifts beyond ±16",
        file=sys.stderr,
    )
    if w >= 96:
        regions.extend(
            (f"block-{i}", i * w // 4, (i + 1) * w // 4) for i in range(4)
        )
    if w > 32:
        regions.extend([("left-inner", 0, 8), ("right-inner", w - 8, w)])
    for label, lo, hi in regions:
        if vertical:
            label = label.replace("left", "top").replace("right", "bottom")
        ry, rx = min(16, h // 5), min(16, w // 5)
        left, right = max(lo, 1), min(hi, w - 1)
        top = 1
        if right <= left or h <= 2 * top:
            print(f"alignment={label} manual review: small region", file=sys.stderr)
            continue
        step = max(1, (right - left) // 1024)
        samples, rx_ok, ry_ok = edge_samples(ref, left, right, step)
        if not rx_ok:
            rx = 0
        if not ry_ok:
            ry = 0
        if samples is None:
            print(f"alignment={label} manual review: low texture", file=sys.stderr)
            continue
        y, x = samples
        centre = ref[y, x]

        original_error = abs(centre - patch[y, x])
        baseline = original_error.mean()

        def score(dy, dx):
            # Keep out-of-bounds samples at baseline, never reward dropping edges.
            yy, xx = y + dy, x + dx
            valid = (yy >= 0) & (yy < h) & (xx >= 0) & (xx < w)
            if valid.all():
                return abs(centre - patch[yy, xx]).mean()
            residual = original_error.copy()
            residual[valid] = abs(centre[valid] - patch[yy[valid], xx[valid]])
            return residual.mean()

        if baseline < 3:
            continue
        best = (baseline, 0, 0)
        for stride in (4, 2, 1):
            _, cy, cx = best
            radius = 16 if stride == 4 else 2 * stride
            for dy in range(max(-ry, cy - radius), min(ry, cy + radius) + 1, stride):
                for dx in range(
                    max(-rx, cx - radius), min(rx, cx + radius) + 1, stride
                ):
                    value = score(dy, dx)
                    if (value, abs(dy) + abs(dx)) < (
                        best[0],
                        abs(best[1]) + abs(best[2]),
                    ):
                        best = value, dy, dx
        if best[0] > baseline * 0.5:
            # A thin line may lie entirely between coarse samples.
            for dy in range(-ry, ry + 1):
                for dx in range(-rx, rx + 1):
                    value = score(dy, dx)
                    if (value, abs(dy) + abs(dx)) < (
                        best[0],
                        abs(best[1]) + abs(best[2]),
                    ):
                        best = value, dy, dx
        value, dy, dx = best
        if score(dy, 0) == value:
            dx = 0
        if score(0, dx) == value:
            dy = 0
        if vertical:
            dy, dx = dx, dy
        if value + 1 < baseline * 0.7:
            parser.error(
                f"shifted {label} dy={dy} dx={dx} edge_mae={baseline:.2f}->{value:.2f}"
            )
        if baseline > 12:
            print(
                f"alignment={label} manual review: uncertain structure", file=sys.stderr
            )


def seam_displacement(a, b, *, evidence=False):
    # Keep channel differences before averaging to catch equal-mean colours.
    if len(a) < 64 or a.shape[1] < 3:
        return (0, 0.0, "none", False) if evidence else (0, 0.0)
    left, right = a[:, -1], b[:, 0]
    # No translation can be established against a constant reference.
    if not np.ptp(left, axis=0).any() or not np.ptp(right, axis=0).any():
        return (0, 0.0, "flat", False) if evidence else (0, 0.0)
    errors = []
    for i in range(-8, 9):
        delta = left[8:-8] - right[8+i:len(a)-8+i]
        absolute = abs(delta)
        errors.append((abs(delta.mean(1)).mean(), absolute.mean(),
                       np.minimum(absolute, 12).mean()))
    candidates = []
    for mode, curve in zip(("mean", "rgb", "capped"), np.asarray(errors).T):
        best = curve.argmin()
        gain = float(curve[7:10].min() / max(1, curve[best]))
        offset = int(best - 8) if gain > 1 else 0
        # At the search boundary a sloping edge may still be improving.
        severe = abs(offset) >= 4 and (gain >= 1.3 if mode == "capped"
                                     else gain >= 1.6 and abs(offset) < 8)
        candidates.append((severe, gain, offset, mode))
    severe, gain, offset, mode = max(candidates)
    if not severe:
        from inspection import relative_displacement
        motion=relative_displacement(a,b)
        if motion is not None:
            offset,gain=motion
            mode,severe="local",True
    return (offset, gain, mode, severe) if evidence else (offset, gain)


def seam_run(a, b):
    # Look for a jump followed by a return within three columns.
    n = a.shape[1]
    if n < 2:
        return 0
    jump = abs(a[:, -1] - b[:, 0]).mean(1)
    local = np.concatenate([abs(np.diff(z, axis=1)).mean(2) for z in (a, b)], axis=1)
    unusual = jump > np.maximum(36, 4 * np.median(local, axis=1))
    returns = np.zeros(len(a), dtype=bool)
    for i in range(1, min(n, 4)):
        for outer, inner in ((a[:, -1 - i], b[:, 0]), (b[:, i], a[:, -1])):
            returns |= abs(outer - inner).mean(1) < jump * 0.35
    edges = np.flatnonzero(np.diff(np.r_[False, unusual & returns, False]))
    return int(np.max(edges[1::2] - edges[::2], initial=0))


def wide_bands(canvas, k, space):
    # Adjacent same-side strips estimate the local trend away from feathering.
    for gap, width in ((12, 20), (30, 40)):
        span = gap + 2*width
        if space < span or canvas.height < 32:
            continue
        strips = [np.asarray(canvas.crop((k+x, 0, k+x+width, canvas.height)), np.float32)
                  for x in (-span, -gap-width, gap, gap+width)]
        colors = np.stack([a.mean(1) for a in strips], axis=1)
        gradients = np.stack([abs(np.diff(a, axis=0)).mean((1,2)) for a in strips], axis=1)
        start = stop = None
        for y in sorted(set(range(0, canvas.height-31, 16)) | {canvas.height-32}):
            outer, left, right, far = colors[y:y+32].mean(0)
            jump = left-right
            jump -= jump.mean()
            slopes = np.stack([outer-left, right-far])
            slopes -= slopes.mean(1, keepdims=True)
            trend = abs(slopes).max(0) * (2*gap+width) / width
            a,b,c,d = gradients[y:y+31].mean(0)
            if (np.any(abs(jump) > 9 + 1.25*trend)
                    or abs(b-c) > max(2.5, .36*max(b,c), 1.6*max(abs(a-b), abs(c-d)))):
                if start is not None and y > stop:
                    yield gap, start, stop
                    start = None
                if start is None:
                    start = y
                stop = y+32
        if start is not None:
            yield gap, start, stop


def flat_step(a, b):
    """Flag a coherent discontinuity above the local gradient on smooth strips."""
    if min(a.shape[1], b.shape[1]) < 4 or len(a) < 16:
        return False
    left, right = a[:, -4:].astype(float), b[:, :4].astype(float)
    slopes = np.concatenate([np.diff(z, axis=1) for z in (left, right)], axis=1)
    step = right[:, 0] - left[:, -1] - np.median(slopes, axis=1)
    quiet = np.abs(slopes).mean((1, 2)) < 1.6
    for sign in (-1, 1):
        for threshold, span, minimum in ((6,32,28),(14,16,16)):
            hits = (sign*step >= threshold) & quiet[:, None]
            counts = np.cumsum(np.pad(hits, ((1,0),(0,0))), axis=0)
            if np.any(counts[span:] - counts[:-span] >= minimum):
                return True
    return False


def seam_metrics(a, b):
    """Measure adjacent RGB bands in floating point for both axes."""
    residual = abs(a.mean(1) - b.mean(1)).mean(1)
    colour = residual.mean()

    def sharp(z):
        return sum(abs(np.diff(z, axis=i)).mean() for i in (0, 1) if z.shape[i] > 1)

    detail = abs(sharp(a) - sharp(b))
    run = seam_run(a, b)
    jump = np.median(abs(a[:, -1] - b[:, 0]).mean(1))
    offset, gain, method, shifted = seam_displacement(a, b, evidence=True)
    # An object several pixels away can dominate the broad strip while
    # the actual join is continuous. Require local evidence in that case.
    inner = abs(sharp(a[:,-4:])-sharp(b[:,:4]))
    adjacent = max(np.median(abs(np.diff(z,axis=1))) for z in (a[:,-4:],b[:,:4])) if a.shape[1]>1 else 0
    # A continuous change of focus can make four-pixel averages diverge.
    # A hard texture cut also changes detail directly at the join.
    boundary = abs(sharp(a[:,-2:])-sharp(b[:,:2]))
    texture_cut = inner > 8 and boundary >= min(8, .75*inner)
    abrupt = detail > 14 and (texture_cut or jump > max(6,1.6*adjacent) or run >= 8)
    severe = (run >= 40 or (colour > 24 and jump > 24) or abrupt
              or (detail > 12 and jump > 12)
              or shifted)
    return residual, colour, detail, run, jump, offset, gain, method, severe


def seams(canvas, x, w, vertical=False, *, native_verified=False):
    if vertical:
        canvas = canvas.transpose(Image.Transpose.TRANSPOSE)
    worst = "ok"
    axis = "x" if vertical else "y"
    spans = "cols" if vertical else "rows"
    for side, k, space in (("left", x, x), ("right", x + w, canvas.width - x - w)):
        if vertical:
            side = "top" if side == "left" else "bottom"
        n = min(16, w, space)
        if not n:
            continue
        import vision

        result = vision.lines(canvas, k, min(w, space))
        if result is None:
            print(f"lines={side} skipped", file=sys.stderr)
        else:
            total, gaps = result
            status = "WARNING" if gaps else ("OK" if total else "NO_EVIDENCE")
            print(
                f"{status} lines={side} segments={total} unmatched_{axis}={gaps}",
                file=sys.stderr,
            )
        warn = result is not None and bool(gaps)
        from inspection import boundary_flags
        flags=boundary_flags(canvas,k,min(w,space))
        if flags:
            warn=True
            print(f"WARNING environment={side} risks={','.join(flags)} manual review",file=sys.stderr)
        for gap, lo, hi in wide_bands(canvas, k, min(w, space)):
            warn = True
            print(f"WARNING wide_band={side} gap={gap} {spans}=[{lo},{hi}) manual review", file=sys.stderr)
        a, b = np.split(
            np.asarray(canvas.crop((k - n, 0, k + n, canvas.height)), dtype=float),
            2,
            axis=1,
        )
        residual, colour, detail, run, jump, offset, gain, method, severe = seam_metrics(a, b)
        # After strong decimation the 16-pixel band may span a different
        # object. Keep the alert, but require a discontinuity for rejection
        # when the original join passed at full scale.
        if (native_verified and severe and detail>14 and jump<=10 and run<8
                and abs(offset)<4 and n>=4):
            adjacent = max(np.median(abs(np.diff(z,axis=1))) for z in (a[:,-4:],b[:,:4]))
            if jump<=adjacent:
                print(f"WARNING scale_dependent_detail={side}",file=sys.stderr)
                severe=False
        if flat_step(a, b):
            warn = True
            print(f"WARNING flat_step={side} manual review", file=sys.stderr)
        if len(residual) >= 16:
            windows = np.lib.stride_tricks.sliding_window_view(residual, 16)
            persistent = np.percentile(windows, 25, axis=1) > 48
            bounds = np.flatnonzero(np.diff(np.r_[False, persistent, False]))
            for lo, hi in bounds.reshape(-1, 2):
                warn = True
                print(
                    f"WARNING local_band={side} {spans}=[{lo},{hi + 15}) manual review",
                    file=sys.stderr,
                )

        warn = (warn or severe or detail > 12 or colour > 24 or run >= 8
                or (abs(offset) >= 4 and gain >= 1.6))
        severity = "rework" if severe else "minor" if warn else "ok"
        if severe or (warn and worst == "ok"):
            worst = severity
        print(
            f"{'WARNING' if warn else 'OK'} seam={side} rgb={colour:.2f} sharpness={detail:.2f} stripe_{spans}={run} jump={jump:.2f} offset={offset} gain={gain:.2f} metric={method} severity={severity}",
            file=sys.stderr,
        )

    return worst


def require_seams(canvas, start, width, vertical, *, native_verified=False):
    severity = seams(canvas, start, width, vertical,native_verified=native_verified)
    if severity == "rework":
        raise ValueError("severe seam: 拒绝保存，请重扩问题侧后重新合成")
    return severity


def seam_guard(job):
    """Retain minor warnings across native, historical and resized joins."""
    def check(*args, **kwargs):
        severity = require_seams(*args, **kwargs)
        if severity == "minor":
            job.review = True
        if getattr(job, "seam_severity", None) != "minor":
            job.seam_severity = severity
        return severity
    return check
