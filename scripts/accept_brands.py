"""Real-photo CLI parity and scene evaluation, using local images only."""
import argparse
import json
from workflow import decision
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

from test_audit import run


def main(root, enhanced=False, no_rich=False):
    from native_runtime import opencv
    cv2 = opencv()
    cv2.setNumThreads(3)
    cases = json.loads(Path(__file__).with_name("brand_cases.json").read_text(encoding="utf-8"))
    hits = 0
    with TemporaryDirectory() as folder:
        auto, manual, sheet = [Path(folder)/(k+".png") for k in ("auto","manual","sheet")]
        opts = ["--width",480,"--fit","pad","--overwrite"]
        print("mode", "ordinary" if no_rich else ("rich+finish" if enhanced else "rich-v3"), flush=True)
        if no_rich:
            opts.append("--no-rich")
        elif enhanced:
            opts.extend(["--rich", "--finish"])
        for filename, expected in cases.items():
            src = root/filename
            log = run(src,auto,*opts,"--recipe","auto")
            record = decision(log)
            scene, light = record["scene"], record["light"]
            name = record["recipe"]
            run(src,manual,*opts,"--recipe",name)
            np.testing.assert_array_equal(Image.open(auto), Image.open(manual))
            if filename in ("in-ac2.jpg","in-c5-road1.jpg","in-g2.jpg","in-y2.jpg"):
                preview = run(src,sheet,*opts,"--mode","preview")
                assert "recommended="+name+" " in preview
            hits += scene in expected
            print(filename, expected, scene, light, name, scene in expected)
    print(f"scene={hits}/{len(cases)} pixel parity PASS")
    if hits != len(cases):
        raise SystemExit("scene regression")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("optimized Python disables assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--enhanced", action="store_true")
    mode.add_argument("--no-rich", action="store_true")
    main(**vars(parser.parse_args()))
