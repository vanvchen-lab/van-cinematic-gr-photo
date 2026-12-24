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
        if args.archive:
            report["zip_sha256"] = digest(args.archive)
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
