"""Run a portable handoff check from an installed skill. Never upload or edit the sources."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import platform
import subprocess
import sys
import zipfile

from photo_input import open_photo
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
WIDE = {"xpan", "univisium"}


def digest(path, algorithm="sha256"):
    with path.open("rb") as source:
        return hashlib.file_digest(source, algorithm).hexdigest()


def check_archive(path, root=ROOT):
    """Compare every shipped file with the installation without extracting again."""
    seen = set()
    with zipfile.ZipFile(path) as archive:
        for item in archive.infolist():
            if item.is_dir():
                continue
            name = PurePosixPath(item.filename)
            if (len(name.parts) < 2 or name.parts[0] != "van-cinematic-gr-photo"
                    or "\\" in item.filename or ".." in name.parts or ":" in item.filename
                    or name in seen):
                raise ValueError(f"invalid archive member {item.filename}")
            seen.add(name)
            target = root.joinpath(*name.parts[1:])
            if not target.resolve().is_relative_to(root.resolve()):
                raise ValueError(f"file outside installation {name}")
            with archive.open(item) as source:
                if hashlib.file_digest(source, "sha256").hexdigest() != digest(target):
                    raise ValueError(f"installed file differs from archive {name}")
    for required in ("SKILL.md", "scripts/cinematic_frame.py", "scripts/accept_delivery.py",
                     "luts/manifest.json", "luts/rich/manifest.json"):
        if PurePosixPath("van-cinematic-gr-photo", required) not in seen:
            raise ValueError(f"incomplete archive, missing {required}")
    return len(seen)


def verify_sources(sources, manifest):
    """Match by unique basename AND SHA-256. Never open a manifest path."""
    actual={key:digest(p) for key,p in sources.items()}
    if len(set(actual.values()))!=len(actual):
        raise ValueError("identical bytes in different scene inputs")
    if manifest is None:
        return
    names={}
    for line in manifest.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        try:
            checksum,rel=line.split("  ",1)
        except ValueError as exc:
            raise ValueError("invalid SHA256SUMS entry") from exc
        name=PurePosixPath(rel).name
        if (not name or name in names or len(checksum)!=64 or
                any(c not in "0123456789abcdef" for c in checksum.lower())):
            raise ValueError("ambiguous or invalid source manifest")
        names[name]=checksum.lower()
    for key,path in sources.items():
        if names.get(path.name)!=actual[key]:
            raise ValueError(f"source manifest mismatch: {key} {path.name}")


def verify_kit(source, assets):
    """Validate the published canvas, original rectangle, mask and live snapshot."""
    from colour_io import working_rgb
    from safeguards import digest as pixels
    from expansion import read
    from PIL import ImageChops
    canvas,mask,prompt,metadata=assets
    meta=read(metadata)
    name=meta["generation"]
    if not (name.startswith(".generation-") and Path(name).name==name
            and "/" not in name and "\\" not in name):
        raise ValueError("invalid kit generation")
    snap=metadata.parent/name
    if snap.is_symlink() or snap.resolve().parent!=metadata.parent.resolve():
        raise ValueError("invalid kit generation root")
    hashes={f.name:digest(f) for f in assets}
    if any(digest(snap/f.name)!=hashes[f.name] for f in assets):
        raise ValueError("published asset differs from active generation")
    if {p.name:hashes[p.name] for p in assets[:-1]}!=meta["files"]:
        raise ValueError("kit file digest mismatch")
    with open_photo(source) as raw:
        im=working_rgb(raw)
        w,h=im.size
        expected=pixels(im)
    with Image.open(canvas) as c, Image.open(mask) as m:
        x,y=meta["paste_x"],meta["paste_y"]
        region=(x,y,x+w,y+h)
        if (c.mode!="RGB" or m.mode!="L" or m.size!=c.size or x<0 or y<0
                or x+w>c.width or y+h>c.height or c.size==(w,h)
                or meta["canvas"]!=list(c.size) or meta["original"]!=[w,h]
                or meta["sha256"]!=expected or pixels(c.crop(region))!=expected
                or pixels(c)!=meta["canvas_sha256"]):
            raise ValueError("kit source or dimensions changed")
        target=Image.new("L",c.size,255)
        target.paste(0,region)
        if ImageChops.difference(m,target).getbbox() is not None:
            raise ValueError("kit mask covers source or misses extension")
    return dict(generation=name,hashes=hashes,source_pixels=expected,
                original_unchanged=True,mask_exact=True)


def check_orientation(default, control, fmt):
    with Image.open(default) as image, Image.open(control) as raw:
        expected = raw.transpose(Image.Transpose.ROTATE_270) if fmt in WIDE else raw
        if (image.size != expected.size or image.mode != expected.mode
                or image.tobytes() != expected.tobytes()):
            raise ValueError(f"{fmt} pixel orientation mismatch")
        if image.width >= image.height or (raw.width > raw.height) != (fmt in WIDE):
            raise ValueError(f"unexpected {fmt} dimensions {image.size} {raw.size}")
        return {"default": image.size, "no_rotate": raw.size,
                "clockwise": 90 if fmt in WIDE else 0, "pixel_match": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("portrait", "night", "landscape", "out"):
        parser.add_argument("--"+key, required=True, type=Path)
    parser.add_argument("--archive", type=Path, help="original release ZIP for byte comparison")
    parser.add_argument("--source-manifest",type=Path,help="optional SHA256SUMS for exact handoff sources")
    parser.add_argument("--archive-sha256",help="expected complete ZIP SHA-256")
    parser.add_argument("--full-models", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    if out.is_relative_to(ROOT):
        parser.error("choose a new output directory outside the skill")
    sources = {k: getattr(args, k).resolve() for k in ("portrait", "night", "landscape")}
    for path in sources.values():
        if not path.is_file():
            parser.error(f"missing photograph {path}")
    if len(set(sources.values())) != 3:
        parser.error("use three different photographs")
    out.mkdir(parents=True, exist_ok=False)
    report = dict(python=sys.version, executable=sys.executable, system=platform.platform(),
                  skill_md5=digest(ROOT/"SKILL.md", "md5"), full_models=args.full_models,
                  checks={}, orientation={}, sources={}, errors=[], pending=[], review=[])
    for key, path in sources.items():
        report["sources"][key] = dict(name=path.name, sha256=digest(path))

    def record():
        (out/"summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n",
                                        encoding="utf-8", newline="\n")

    def run(label, script, *flags):
        cmd = [sys.executable, "-B", str(ROOT/"scripts"/(script+".py")), *map(str, flags)]
        print("Running", label, flush=True)
        log = out/(label+".log")
        with log.open("xb") as stream:
            result = subprocess.run(cmd, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)
        report["checks"][label] = dict(command=cmd, code=result.returncode, log=log.name,
                                       log_sha256=digest(log))
        record()
        if result.returncode:
            raise RuntimeError(f"{label} failed with code {result.returncode}, see {log.name}")
        return log.read_text("utf-8", errors="replace")

    def frame(label, source, *flags, studio=False):
        path = out/(label+".png")
        log = run(label, "cinematic_frame", sources[source], "-o", path, *flags)
        event = json.loads(next(s[12:] for s in reversed(log.splitlines())
                                if s.startswith("result_json=")))
        row = report["checks"][label]
        row["result"] = event
        row["warnings"] = [s for s in log.splitlines() if s.startswith("WARNING ")]
        if event.get("review") or row["warnings"]:
            report["review"].append(label)
        if event["state"] == "pending_generation" and studio:
            assets = [out/(label+"_outpaint"+s) for s in
                      (".png", "_mask.png", "_prompt.txt", "_meta.json")]
            if path.exists() or not all(p.is_file() and p.stat().st_size for p in assets):
                raise ValueError(f"{label} incomplete expansion handoff")
            row["kit"]=verify_kit(sources[source],assets)
            report["pending"].append(label)
        elif event["state"] == "completed" and path.is_file():
            with Image.open(path) as image:
                row["size"] = image.size
                image.verify()
            row["sha256"] = digest(path)
            if studio:
                from workflow import decision
                row["selection"] = decision(log)
        else:
            raise ValueError(f"{label} missing frame or unexpected workflow state")
        record()
        return path

    try:
        report["source_manifest_verified"]=False
        verify_sources(sources,args.source_manifest)
        if args.source_manifest:
            report["source_manifest_verified"]=True
            report["source_manifest_sha256"]=digest(args.source_manifest)
        if args.archive_sha256 and not args.archive:
            raise ValueError("--archive-sha256 requires --archive")
        if args.archive:
            report["zip_sha256"] = digest(args.archive)
            if args.archive_sha256 and args.archive_sha256.lower()!=report["zip_sha256"]:
                raise ValueError("unexpected archive SHA-256")
            report["archive_members_verified"] = check_archive(args.archive)
        run("rules", "check_rule_sync")
        run("luts", "verify_luts", "--distribution")
        run("strict", "cinematic_frame", "--self-check", "--strict",
            *(["--full-models"] if args.full_models else []))
        for fmt, recipe, key in (("xpan", "gr_snap", "landscape"),
                                 ("univisium", "gr_night", "night"),
                                 ("portrait195", "canon_portrait", "portrait"),
                                 ("portrait20", "film_grit", "portrait")):
            flags = ("--format", fmt, "--recipe", recipe, "--fit", "pad", "--width", 960)
            primary = frame(fmt, key, *flags)
            raw = frame(fmt+"-control", key, *flags, "--no-deliver-rotate")
            report["orientation"][fmt] = check_orientation(primary, raw, fmt)
        for recipe, key in (("film_grit", "night"), ("sony_fl", "landscape"),
                            ("fuji_chrome", "landscape")):
            frame(recipe, key, "--format", "univisium", "--recipe", recipe,
                  "--fit", "pad", "--width", 1280)
        for key in sources:
            frame("studio-"+key, key, "--studio", studio=True)
    except Exception as exc:
        report["errors"].append(f"{type(exc).__name__}: {exc}")
    finally:
        for key, path in sources.items():
            if not path.is_file() or digest(path) != report["sources"][key]["sha256"]:
                report["errors"].append(f"source changed: {key}")
        report["status"] = "FAIL" if report["errors"] else "PASS"
        record()
    print(report["status"], out/"summary.json", "pending", report["pending"], "review", report["review"])
    for message in report["errors"]:
        print(message, file=sys.stderr)
    return int(bool(report["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
