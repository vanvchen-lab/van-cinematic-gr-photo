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


from safeguards import flag


def check_alignment(ref, patch, parser, vertical=False):
    if vertical:
        ref, patch = ref.T, patch.T
    if np.array_equal(ref, patch):
        print("alignment_mae=0.000 identical channel")
        if np.ptp(ref) < 12:
            flag("low_texture")
            print("manual review: low texture", file=sys.stderr)
        return
    flag("alignment_scale")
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
            flag("small_region")
            print(f"alignment={label} manual review: small region", file=sys.stderr)
            continue
        step = max(1, (right - left) // 1024)
        samples, rx_ok, ry_ok = edge_samples(ref, left, right, step)
        if not rx_ok:
            rx = 0
        if not ry_ok:
            ry = 0
        if samples is None:
            flag("low_texture")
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
            flag("uncertain_structure")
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
        motion=relative_displacement(a,b,explain=True)
        if motion is not None:
            offset,gain,continuous=motion
            mode,severe=("slope",False) if continuous else ("local",True)
            if continuous:
                from inspection import detail_displacement
                detail = detail_displacement(a, b)
                if detail is not None and abs(detail[0]-offset)>1:
                    offset,gain=detail
                    mode,severe="texture",True
        else:
            from inspection import detail_displacement
            motion = detail_displacement(a, b)
            if motion is not None:
                offset, gain = motion
                mode, severe = "texture", True
    return (offset, gain, mode, severe) if evidence else (offset, gain)


def _oblique_line(a, b, start, stop):
    """Look for a continuous thin line crossing the join at a shallow angle.

    A stripe exactly on the boundary is still a defect. To explain a long
    run by perspective, its subpixel centre must travel over the join and
    continue on the opposite side in independently observed rows. Retain
    the original run for manual review in either case.
    """
    n = stop-start
    if n < 40 or min(a.shape[1],b.shape[1])<4:
        return False
    lo = max(0,start-2*n)
    hi = min(len(a),stop+2*n)
    strip = np.concatenate((a[lo:hi,-4:], b[lo:hi,:4]),axis=1).mean(2)
    mid = slice(start-lo,stop-lo)
    background = .5*(strip[:,0]+strip[:,-1])
    signal = strip[:,1:-1]-background[:,None]
    polarity = np.sign(np.median(signal[mid,2:4].mean(1)))
    weight = np.maximum(0.,polarity*signal-12.)
    area = weight.sum(1)
    centre = (weight @ (np.arange(6)-2.5))/np.maximum(1.,area)
    row = np.arange(lo,hi)-(start+stop-1)*.5
    intercept = centre[mid].mean()
    slope = (centre[mid]@row[mid])/(row[mid]@row[mid])
    if abs(slope)*n < .55 or abs(slope)>.08:
        return False
    support = np.median(area[mid])
    if support < 70.:
        return False
    prediction = intercept+slope*row
    error = abs(centre-prediction)
    # Demand a second observation across the boundary well beyond the
    # suspected stripe. A fixed line, a step or a one-sided streak fails.
    crosses = np.flatnonzero((prediction*np.sign(intercept)<-.18)
                             & (np.abs(row)>.5*n))
    if not len(crosses):
        return False
    end = int(crosses[np.argmin(abs(row[crosses]))])
    if end < 8 or end+8 >= len(centre):
        return False
    segment = slice(min(start-lo,end-8),max(stop-lo,end+9))
    return (np.percentile(error[mid],90)<.13 and np.percentile(error[segment],95)<.19
            and np.percentile(area[segment],5)>.56*support
            and np.percentile(area[segment],95)<1.65*support
            and np.median(centre[end-8:end+9])*np.sign(intercept)<-.10)


def _optical_ridge(a, b, start, stop):
    """Recognise a narrow natural ridge from its two imaged shoulders.

    A constant digital bar cannot supply subpixel drift or a continuous
    optical profile on *both* sides. Keep any independent step or motion.
    """
    if min(a.shape[1], b.shape[1]) < 5 or stop-start < 40:
        return False
    left = a[start:stop, -5:][:, ::-1].mean(2)
    right = b[start:stop, :5].mean(2)
    if min(left[:, 0].std(), right[:, 0].std()) < 1.:
        return False
    for core, outer in ((left, right), (right, left)):
        # Choose sign so a dark valley and a light ridge use one test.
        sign = np.sign(np.median(outer[:, 0]-core[:, 0]))
        c, o = sign*core, sign*outer
        jump = o[:, 0]-c[:, 0]
        if np.percentile(jump, 10) < 36 or np.percentile(c[:, 3]-c[:, 1], 25) < 30:
            continue
        # Soft focus. The slope starts before the suspected join, extends
        # across it and then reverses within the opposing shoulder.
        soft = ((o[:, 1]-o[:, 0] > .18*jump) & (o[:, 2]-o[:, 1] > .1*jump)
                & (c[:, 2]-c[:, 1] > .42*jump) & (c[:, 3]-c[:, 2] > .1*jump)
                & (np.abs(c[:, 1]-c[:, 0]) < .85*jump))
        # A sharpened thin line has complementary overshoot on both
        # flanks and a moving centre between the two darkest samples.
        ring = ((o[:, 0]-o[:, 1] > .07*jump) & (c[:, 2]-c[:, 3] > .07*jump)
                & (np.abs(o[:, 0]-c[:, 2]) < .29*jump)
                & (np.abs(c[:, 0]-c[:, 1]) < .40*jump))
        drift = c[:, 0]-c[:, 1]
        thirds = [np.median(z) for z in np.array_split(drift, 3)]
        if soft.mean() >= .65 and np.ptp(thirds) >= 3:
            return True
        if (ring.mean() >= .68 and min(thirds) < -3 and max(thirds) > 3
                and np.ptp(thirds) > .12*np.median(jump)):
            return True
    return False


def seam_run(a, b, *, evidence=False):
    # Look for a jump followed by a return within three columns.
    n = min(a.shape[1],b.shape[1])
    if n < 2:
        return (0,0) if evidence else 0
    jump = abs(a[:, -1] - b[:, 0]).mean(1)
    local = np.concatenate([abs(np.diff(z, axis=1)).mean(2) for z in (a, b)], axis=1)
    unusual = jump > np.maximum(36, 4 * np.median(local, axis=1))
    returns = np.zeros(len(a), dtype=bool)
    for i in range(1, min(n, 4)):
        for outer, inner in ((a[:, -1 - i], b[:, 0]), (b[:, i], a[:, -1])):
            returns |= abs(outer - inner).mean(1) < jump * 0.35
    edges = np.flatnonzero(np.diff(np.r_[False, unusual & returns, False]))
    longest = int(np.max(edges[1::2] - edges[::2], initial=0))
    if not evidence:
        return longest
    textured = longest >= 40 and _continuous_detail(a,b)
    fixed = max((int(t-s) for s,t in zip(edges[::2],edges[1::2])
                 if t-s >= 40 and not _oblique_line(a,b,s,t)
                 and not _optical_ridge(a,b,s,t)
                 and not (textured and _textured_profile(a,b,s,t))),default=0)
    return longest,fixed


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


def _coherent_boundary(a, b):
    """Require a large one-way jump at the join across most scanlines.

    Broad averages can cancel a step on a smooth gradient or miss a narrow
    stripe on a noisy background. Check the adjacent pixels and subtract
    the usual local slope. Tiny or weak differences stay review-only.
    """
    if len(a) < 80 or min(a.shape[1], b.shape[1]) < 4:
        return False
    left = a[:, -4:].mean(2)
    right = b[:, :4].mean(2)
    jump = right[:, 0] - left[:, -1]
    sign = np.sign(np.median(jump))
    if np.mean(sign * jump > 9.) < .92:
        return False
    slopes = np.concatenate([np.diff(side, axis=1) for side in (left, right)], axis=1)
    step = sign * (jump - np.median(slopes, axis=1))
    # A uniform step of 24 levels remains a warning. Count only stronger
    # supported changes, allowing for highlight clipping on part of a join.
    if np.median(step) < 21 or np.mean(step > 10) < .90 or np.mean(step) <= 24:
        return False
    if np.median(step) > 3.5 * np.median(np.abs(slopes)):
        return True
    # A uniform digital stripe can sit on a very textured original.
    return any(np.ptp(side) <= 1 and np.std(outside) > 5 for side, outside in
               ((left[:, -1], right[:, 0]), (right[:, 0], left[:, -1])))


def _clipped_step(a, b):
    """Estimate a coherent exposure step on the unclipped part of a join.

    After a darkening, a third of a night scene can clip at zero. Use the
    remaining scanlines as witnesses and require the inferred step to
    predict both the clipped and textured sides. Test in both directions.
    """
    if len(a)<96 or min(a.shape[1],b.shape[1])<4:
        return False
    for outer, inner in ((a[:, -4:][:, ::-1], b[:, :4]), (b[:, :4], a[:, -4:][:,::-1])):
        x, y = outer[:,0], inner[:,0]
        clipped = (y<=1.) | (y>=254.)
        if clipped.mean()<.025:
            continue
        support = (y>3.) & (y<252.) & (x>4.) & (x<251.)
        if support.mean()<.12 or support.any(1).sum()<48:
            continue
        step = np.median((y-x)[support])
        if abs(step)<32:
            continue
        y2 = np.clip(x+step, 0.,255.)
        residual = np.abs(y-y2)
        if np.mean(residual<9.)<.82 or np.median(residual[support])>5.:
            continue
        # A natural spatial gradient continues through the next columns.
        # Insist on an isolated break, and equivalent clipping on the
        # neighbouring column, to avoid accepting a one-pixel stripe here.
        gradient = np.hstack((outer[:,0]-outer[:,1],inner[:,1]-inner[:,0]))
        beyond = np.abs(inner[:,1]-np.clip(outer[:,1]+step,0.,255.))
        if np.median(np.abs(gradient))<.22*abs(step) and (beyond<14.).mean()>.72:
            return True
    return False


def _continuous_detail(a, b):
    """Check that resolved details cross the boundary without translation.

    Smooth gradients, a uniformly coloured bar or repeated features with
    ambiguous peaks are not evidence. Require a distinct, unshifted peak
    both on the join and on each of the two independent nearby pairs.
    """
    if len(a)<240 or min(a.shape[1], b.shape[1])<3:
        return False
    z = np.hstack((a[:,-2:].mean(2), b[:,:2].mean(2)))
    d = z[2:]-z[:-2]
    d /= np.sqrt(36.+d*d)
    for i in (1,0,2):
        left = d[8:-8,i]
        right = np.lib.stride_tricks.sliding_window_view(d[:,i+1],17)
        norm = np.sqrt(np.sum(left*left)*np.sum(right*right,axis=0))
        weight = np.sum(right*left[:,None],axis=0)/np.maximum(5.,norm)
        far = max(weight[:6].max(),weight[11:].max())
        if weight.argmax()!=8 or weight[8]<max(.26,far+.075):
            return False
    return True


def _textured_profile(a,b,s,t):
    """A continuous feature with two resolved, correlated edge slopes."""
    if min(a.shape[1],b.shape[1])<4:
        return False
    patch = np.hstack((a[s:t,-4:].mean(2),b[s:t,:4].mean(2)))
    x,y = np.diff(patch[:,3]),np.diff(patch[:,4])
    x,y = x-x.mean(), y-y.mean()
    if min(x.std(),y.std())<1. or x@y < .25*np.sqrt((x@x)*(y@y)):
        return False
    steps = np.diff(patch,axis=1)
    profile = np.abs(np.median(steps,axis=0))
    level = profile[3]
    if level<36 or np.std(steps[:,3])<2:
        return False
    # The opposing edge and at least one softer, graded shoulder
    # distinguish an optical feature from a sharp rectangular stripe.
    # A digital strip can carry the original texture and therefore
    # correlate perfectly. Test the *same* flank as the return: a hard
    # opposing edge followed by a flat shelf cannot borrow a shoulder
    # from a textured object on the other side of the join.
    signed = np.median(steps,axis=0)
    for flank in (signed[:3][::-1],signed[4:]):
        for k in range(2):
            if (flank[k]*signed[3] < -.78*level**2 and
                    abs(flank[k+1]) < .16*level and
                    (not k or abs(flank[0]) < .26*level)):
                return False
    outer = np.delete(profile,3)
    return (np.count_nonzero(outer>.12*level)>=2 and
            np.sum(np.minimum(outer,.50*level))>.67*level)


def _clipped_bar(a,b):
    """A sustained clipped line with detail returning on each side."""
    if len(a)<56 or min(a.shape[1], b.shape[1])<3:
        return False
    edge=np.abs(a[:,-1]-b[:,0]).mean(1)
    if (edge>11).sum()<49:
        return False
    for band in (a[:,::-1], b):
        top=band[:,0]
        clipped=(top.min(1)>=254.9)|(top.max(1)<=.1)
        if clipped.sum()<49:
            continue
        for k in range(1,min(band.shape[1],4)):
            contrast=np.abs(top-band[:,k]).mean(1)
            present=clipped & (edge>11) & (contrast>11)
            totals=np.cumsum(np.r_[0,present])
            if (totals[56:]-totals[:-56]).max()>=49:
                return True
    return False


def _local_edges(a,b):
    """Localized paired discontinuities invalidate a global focus match."""
    if len(a)<64 or min(a.shape[1],b.shape[1])<4:
        return False
    edge=np.abs(a[:,-1]-b[:,0]).mean(1)
    for band in (a[:,::-1], b):
        delta=np.abs(np.diff(band[:,:4],axis=1)).mean(2)
        for k in (0,1):
            # Check both flanks in the same window. Motion on a lone
            # diagonal edge or a changing blur cannot explain both.
            hit=(edge>40)&(delta[:,k]>40)
            support=np.cumsum(np.r_[0,hit])
            score=np.minimum(edge,delta[:,k])-.48*delta[:,k+1]-.27*k*delta[:,0]
            mass=np.cumsum(np.r_[0.,np.clip(score,0.,100.)],dtype=np.float64)
            if np.any((support[64:]-support[:-64]>=40)&(mass[64:]-mass[:-64]>64*32)):
                return True
    return False


def _block_motion(a, b, offset, gain):
    """Look for the same small displacement at both neighbouring JPEG blocks.

    A periodic texture can favour a false shift at each 8-pixel block.
    Retain a fault when either reference disagrees or the centre has
    appreciably stronger evidence. No exception for actual steps or bars.
    """
    if len(a)<240 or min(a.shape[1], b.shape[1])<12 or gain>1.25:
        return False
    from inspection import relative_displacement
    for band in (a,b):
        cut=band.shape[1]-8 if band is a else 8
        other=relative_displacement(band[:,:cut],band[:,cut:],explain=True)
        if (not other or other[0]!=offset or other[2]
                or abs(other[1]-gain)>.045):
            return False
    return True


def seam_metrics(a, b):
    """Measure adjacent RGB bands in floating point for both axes."""
    residual = abs(a.mean(1) - b.mean(1)).mean(1)
    colour = residual.mean()

    def sharp(z):
        return sum(abs(np.diff(z, axis=i)).mean() for i in (0, 1) if z.shape[i] > 1)

    detail = abs(sharp(a) - sharp(b))
    run, fixed = seam_run(a, b, evidence=True)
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
    strong = colour > 24 and jump > 24
    if shifted and method=="local" and jump<=3 and _block_motion(a,b,offset,gain):
        method,shifted="periodic",False
    if (strong or shifted or abrupt) and _continuous_detail(a, b):
        # In a textured foreground a large unsigned jump can be normal.
        # Compare the signed change and both local gradients before
        # accepting it for review. Exposure and stripe tests still apply.
        def gradient(z):
            return np.median(np.abs(np.diff(z,axis=1)).mean(2))
        local = min(gradient(a[:,-4:]),gradient(b[:,:4]))
        bias = np.abs(np.median(b[:,0]-a[:,-1],axis=0)).max()
        if strong and jump <= local*1.10 and bias < .25*local:
            strong=False
        # Compare focus immediately across the join, not at the ends of
        # two wide strips. Require continuous structure and no local step.
        if (abrupt and not texture_cut and jump<=local*1.10 and
                bias<.30*local and boundary<.25*min(sharp(a[:,-2:]),sharp(b[:,:2]))
                and not _local_edges(a,b)):
            abrupt=False
        # Capped error can follow one diagonal object instead of the
        # finer unshifted texture. In a repeating pattern, demand the
        # same apparent offset on both neighbouring pairs as well.
        if shifted and gain<2.:
            def motion(x,y):
                return int(np.argmin([np.abs((x[8:-8]-y[8+i:len(x)-8+i]).mean(1)).mean()
                                     for i in range(-8,9)]))-8
            if ((method=="local" and gain<1.35) or
                    (method=="mean" and motion(a[:,-2],a[:,-1])==offset
                     and motion(b[:,0],b[:,1])==offset)):
                method,shifted="aligned",False
    severe = (fixed >= 40 or strong or abrupt
              or (detail > 12 and jump > 12)
              or shifted or _coherent_boundary(a, b) or _clipped_step(a, b)
              or _clipped_bar(a,b))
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
                or method in ("slope", "aligned", "periodic") or (abs(offset) >= 4 and gain >= 1.6))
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
            flag("minor_seam")
            job.review = True
        if getattr(job, "seam_severity", None) != "minor":
            job.seam_severity = severity
        return severity
    return check
