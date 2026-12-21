"""Resource checks, expansion contracts and batch publication."""

import hashlib
import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from PIL import Image


def budget(size):
    w, h = size
    # Full image buffers plus floating-point intermediates in a grading strip.
    if (
        min(size) < 1
        or max(size) > 32768
        or w * h > 50_000_000
        or 40 * w * h + 480 * w * min(h, 192) > 2**31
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


def validate(meta, im, generated, fmt, formats):
    if not isinstance(meta, dict) or meta.get("format") not in tuple(formats):
        raise ValueError("invalid or legacy metadata; rebuild canvas")
    name = meta["format"]
    if fmt and name != fmt:
        raise ValueError("format conflicts with metadata")
    ratio = formats[name]["ratio"]
    width = round(im.height * ratio)
    for key in ("version", "paste_x", "paste_y", "left_px", "right_px", "final_width"):
        if type(meta.get(key)) is not int or meta[key] < 0:
            raise ValueError("invalid metadata field " + key)
    for key, photo in (("original", im), ("canvas", generated)):
        if meta.get(key) != list(photo.size) or any(
            type(i) is not int for i in meta[key]
        ):
            raise ValueError("invalid dimensions " + key)
    x = meta["paste_x"]
    if (
        meta["version"] != 2
        or meta.get("ratio") != ratio
        or meta["final_width"] != width
        or not im.width < generated.width <= width
        or im.height != generated.height
        or x != meta["left_px"]
        or meta["paste_y"]
        or x + im.width + meta["right_px"] != generated.width
        or meta.get("sha256") != digest(im)
    ):
        raise ValueError("source or alignment mismatch")
    blank = Image.new("RGB", generated.size)
    blank.paste(im, (x, 0))
    if digest(blank) != meta.get("canvas_sha256"):
        raise ValueError("canvas digest mismatch")
    del blank
    if digest(generated) == meta["canvas_sha256"]:
        raise ValueError("unchanged canvas; generate masked areas first")
    for side, a, b in (("left", 0, x), ("right", x + im.width, generated.width)):
        if a == b:
            continue
        dark = 0
        for y in range(0, im.height, 128):
            tile = generated.crop((a, y, b, min(y + 128, im.height)))
            dark += np.count_nonzero(np.asarray(tile).max(2) <= 2)
        fraction = dark / ((b - a) * im.height)
        print(
            "WARNING manual review" if fraction >= 0.5 else "checked",
            side,
            f"near_black={fraction:.2%}",
        )
    print(f"format={name} final_width={width} intermediate={generated.width < width}")
    return x


def prompt(meta):
    template = (
        Path(__file__).resolve().parents[1] / "references/prompt-templates.md"
    ).read_text()
    text = template.split("## 一、")[1].split("## 三、")[0].split("\n", 1)[1]
    w, h = meta["canvas"]
    return text.format(width=w, height=h, **meta)


@contextmanager
def staged(targets, overwrite):
    """Keep a per-generation snapshot for multi-file readers. Last target commits."""
    parent = targets[0].parent
    with tempfile.TemporaryDirectory(dir=parent) as folder:
        paths = [Path(folder) / t.name for t in targets]
        yield paths[0]
        snapshot = None
        done = []
        try:
            if len(paths) > 1:
                snapshot = Path(tempfile.mkdtemp(prefix=".generation-", dir=parent))
                for path in paths[:-1]:
                    shutil.copyfile(path, snapshot / path.name)
                manifest = json.loads(paths[-1].read_text())
                manifest["generation"] = snapshot.name
                manifest["files"] = {
                    p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in paths[:-1]
                }
                paths[-1].write_text(json.dumps(manifest, indent=2))
                shutil.copyfile(paths[-1], snapshot / paths[-1].name)
            for i, (src, dst) in enumerate(zip(paths, targets)):
                backup = None
                if overwrite:
                    if dst.is_symlink():
                        raise ValueError("unsafe link")
                    if dst.exists():
                        backup = Path(folder) / f".old-{i}"
                        shutil.copy2(dst, backup)
                    os.replace(src, dst)
                else:
                    os.link(src, dst)
                done.append((dst, backup))
        except BaseException:
            for dst, backup in reversed(done):
                if backup:
                    os.replace(backup, dst)
                else:
                    dst.unlink(missing_ok=True)
            if snapshot:
                shutil.rmtree(snapshot)
            raise
