"""Resource checks, expansion contracts and batch publication."""

import hashlib
from contextvars import ContextVar
import json
import os
import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from PIL import Image


BAND_ROWS = ContextVar("van_band_rows",default=192)


@contextmanager
def narrow_bands(enabled):
    token=BAND_ROWS.set(24 if enabled else 192)
    try:
        yield
    finally:
        BAND_ROWS.reset(token)


def budget(size):
    w, h = size
    # Full image buffers plus floating-point intermediates in a grading strip.
    if (
        min(size) < 1
        or max(size) > 32768
        or w * h > 50_000_000
        or 40 * w * h + 480 * w * min(h, BAND_ROWS.get()) > 2**31
    ):
        raise ValueError(
            "pixel/memory budget exceeded; reduce source or output dimensions"
        )
    return size


def digest(im):
    sha = hashlib.sha256()
    for y in range(0, im.height, 128):
        sha.update(im.crop((0, y, im.width, min(im.height, y + 128))).tobytes())
    return sha.hexdigest()


def target(size, ratio):
    w, h = size
    if w == round(h*ratio) or h == round(w/ratio):
        return size
    if w > h*ratio:
        return w, round(w/ratio)
    return round(h*ratio), h


def screen_ratio(screen, ratio):
    if screen is None:
        return ratio
    if (ratio >= 1 or not isinstance(screen, list) or len(screen) != 2
            or any(type(n) is not int for n in screen)
            or not 0 < screen[0] < screen[1] <= 32768):
        raise ValueError("expected portrait --screen-size WxH")
    return screen[0]/screen[1]


_reviews = ContextVar("review_reasons", default=None)


@contextmanager
def collecting(reasons):
    token = _reviews.set(reasons)
    try:
        yield
    finally:
        _reviews.reset(token)


def flag(reason):
    reasons = _reviews.get()
    if reasons is not None:
        reasons.add(reason)


def inherit_reviews(data):
    reasons = data.get("review_reasons", [])
    if not isinstance(reasons,list) or len(reasons)>64 or any(
            not isinstance(r,str) or not r.isidentifier() or len(r)>64 for r in reasons):
        raise ValueError("invalid review reasons")
    for reason in reasons:
        flag(reason)


def validate(meta, im, generated, fmt, formats):
    if not isinstance(meta, dict) or meta.get("format") not in tuple(formats):
        raise ValueError("invalid or legacy metadata; rebuild canvas")
    name = meta["format"]
    if fmt and name != fmt:
        raise ValueError("format conflicts with metadata")
    ratio = formats[name]["ratio"]
    ratio = screen_ratio(meta.get("screen_size"), ratio)
    width, height = target(im.size, ratio)
    portrait = ratio < 1 or height > im.height
    if portrait:
        for key in ("top_px", "bottom_px", "final_height"):
            if type(meta.get(key)) is not int or meta[key] < 0:
                raise ValueError("invalid metadata field " + key)
        if meta["final_height"] != height:
            raise ValueError("invalid final height")
    for key in ("version", "paste_x", "paste_y", "left_px", "right_px", "final_width"):
        if type(meta.get(key)) is not int or meta[key] < 0:
            raise ValueError("invalid metadata field " + key)
    for key, photo in (("original", im), ("canvas", generated)):
        if meta.get(key) != list(photo.size) or any(
            type(i) is not int for i in meta[key]
        ):
            raise ValueError("invalid dimensions " + key)
    x, y = meta["paste_x"], meta["paste_y"]
    if (
        meta["version"] != (3 if portrait else 2)
        or meta.get("ratio") != ratio
        or meta["final_width"] != width
        or generated.size == im.size
        or not im.width <= generated.width <= width
        or not im.height <= generated.height <= height
        or x != meta["left_px"]
        or y != (meta["top_px"] if portrait else 0)
        or x + im.width + meta["right_px"] != generated.width
        or y + im.height + (meta["bottom_px"] if portrait else 0) != generated.height
        or meta.get("sha256") != digest(im)
    ):
        raise ValueError("source or alignment mismatch")
    blank = Image.new("RGB", generated.size)
    blank.paste(im, (x, y))
    if digest(blank) != meta.get("canvas_sha256"):
        raise ValueError("canvas digest mismatch")
    del blank
    if digest(generated) == meta["canvas_sha256"]:
        raise ValueError("unchanged canvas; generate masked areas first")
    W, H = generated.size
    for side, l, t, r, b in (
        ("left", 0, 0, x, H), ("right", x+im.width, 0, W, H),
        ("top", 0, 0, W, y), ("bottom", 0, y+im.height, W, H)
    ):
        if l == r or t == b:
            continue
        dark = 0
        for row in range(t, b, 128):
            tile = generated.crop((l, row, r, min(row+128, b)))
            dark += np.count_nonzero(np.asarray(tile).max(2) <= 2)
        fraction = dark / ((r-l)*(b-t))
        if fraction >= .5:
            flag("near_black_"+side)
        print(
            "WARNING manual review" if fraction >= 0.5 else "checked",
            side,
            f"near_black={fraction:.2%}",
        )
    print(f"format={name} final_width={width} intermediate={generated.size != (width,height)} final_height={height}")
    return x


def prompt(meta):
    template = (
        Path(__file__).resolve().parents[1] / "references/prompt-templates.md"
    ).read_text(encoding="utf-8")
    text = template.split("## 一、")[1].split("## 三、")[0].split("\n", 1)[1]
    w, h = meta["canvas"]
    return text.format(width=w, height=h, **({"top_px": 0, "bottom_px": 0} | meta))


def _file_operation(operation, *args, **kwargs):
    """Retry only Windows access/sharing/lock failures, for at most 310 ms of sleep."""
    for delay in (.01, .02, .04, .08, .16, None):
        try:
            return operation(*args, **kwargs)
        except OSError as exc:
            if delay is None or getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            time.sleep(delay)


@contextmanager
def writer_lock(parent):
    """Serialize cooperating publishers. Kernel locks expire on process exit."""
    if os.name == "nt":
        import msvcrt
        key = hashlib.sha256(os.path.normcase(str(parent.resolve())).encode()).hexdigest()
        with (Path(tempfile.gettempdir()) / ("van-"+key+".lock")).open("a+b") as handle:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fd = os.open(parent, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


@contextmanager
def staged(targets, overwrite):
    from contextlib import nullcontext
    with writer_lock(targets[0].parent) if len(targets)>1 else nullcontext():
        with _publish(targets, overwrite) as path:
            yield path


@contextmanager
def _publish(targets, overwrite):
    """Keep a per-generation snapshot for multi-file readers. Last target commits."""
    parent = targets[0].parent
    folder = Path(tempfile.mkdtemp(prefix=".van-stage-", dir=parent))
    retain = False
    try:
        paths = [Path(folder) / t.name for t in targets]
        yield paths[0]
        snapshot = None
        done = []
        try:
            if len(paths) > 1:
                snapshot = Path(tempfile.mkdtemp(prefix=".generation-", dir=parent))
                for path in paths[:-1]:
                    shutil.copyfile(path, snapshot / path.name)
                manifest = json.loads(paths[-1].read_text(encoding="utf-8"))
                manifest["generation"] = snapshot.name
                manifest["files"] = {
                    p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in paths[:-1]
                }
                paths[-1].write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="\n")
                if paths[-1].name.endswith("_meta.json"):
                    from expansion import read
                    read(paths[-1])
                shutil.copyfile(paths[-1], snapshot / paths[-1].name)
                journal = dict(generation=snapshot.name, targets=[p.name for p in targets],
                               previous=[p.exists() for p in targets])
                (folder/"recovery.json").write_text(json.dumps(journal), encoding="utf-8")
            for i, (src, dst) in enumerate(zip(paths, targets)):
                backup = None
                if overwrite:
                    if dst.is_symlink():
                        raise ValueError("unsafe link")
                    if dst.exists():
                        backup = Path(folder) / f".old-{i}"
                        shutil.copy2(dst, backup)
                    _file_operation(os.replace, src, dst)
                else:
                    _file_operation(os.link, src, dst)
                done.append((dst, backup))
        except BaseException as failure:
            # Even if one destination stays locked, restore the other files.
            # Never discard the remaining backups after an incomplete rollback.
            retain = True
            errors = []
            for dst, backup in reversed(done):
                try:
                    if snapshot and (dst.is_symlink() or
                                     dst.read_bytes() != (snapshot/dst.name).read_bytes()):
                        raise OSError("destination changed during publication")
                    if backup:
                        _file_operation(os.replace, backup, dst)
                    else:
                        _file_operation(dst.unlink, missing_ok=True)
                except OSError as exc:
                    errors.append(f"{dst} (backup={backup}): {exc}")
            if errors:
                raise OSError(f"rollback incomplete, recovery directory {folder}: "
                              + " | ".join(errors)) from failure
            retain = False
            if snapshot:
                _file_operation(shutil.rmtree, snapshot)
            raise
    finally:
        if not retain:
            _file_operation(shutil.rmtree, folder)
