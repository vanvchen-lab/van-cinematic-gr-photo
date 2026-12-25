"""Replay every original and check both detector paths against fixed scene labels."""
import argparse
import contextlib
import csv
import io
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
from photo_input import open_photo
from PIL import Image, ImageDraw
import cinematic_frame as c
import matching

# Extra development checks, kept separate from the existing reference score.
EXTRA = {
         "in-an1.jpg":["portrait"], "in-1-cyclist.jpg":["portrait"],
         "in-e3.jpg":["portrait"], "in-k2.jpg":["portrait"], "in-k3.jpg":["portrait"],
         "in-m2.jpg":["portrait"], "in-m3.jpg":["portrait"], "in-aj1.jpg":["sunset"], "in-al1.jpg":["dusk"], "in-am1.jpg":["portrait"],
         "in-am2.jpg":["portrait"], "in-dusk-city.jpg":["dusk","sunset"]}


def replay(root, out):
    from native_runtime import opencv
    cv2 = opencv()
    cv2.setNumThreads(1)
    labels = json.loads(Path(__file__).with_name("brand_cases.json").read_text(encoding="utf-8"))
    paths = sorted(root.glob("in-*.jpg"))
    missing = (labels.keys() | EXTRA.keys()) - {p.name for p in paths}
    if missing:
        raise ValueError(sorted(missing))
    out.mkdir(parents=True,exist_ok=False)
    boards = {mode:Image.new("RGB",(960,108*((len(paths)+7)//8))) for mode in ("model","pixels")}
    misses = []
    with (out/"measure.csv").open("w",encoding="utf-8",newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow("name mode scene recipe detector black0 black1 white0 white1 chroma0 chroma1".split())
        for i,p in enumerate(paths):
            with open_photo(p) as raw:
                im = c.working_rgb(raw,argparse.ArgumentParser())
            src,_ = c.compose(im,2.66,"pad",480,.5,.5)
            def stats(im):
                y = np.asarray(im.convert("L"))
                return (round((y<5).mean(),6),round((y>250).mean(),6),
                        round(np.ptp(np.asarray(im),axis=2).mean(),3))

            for mode,board in boards.items():
                with contextlib.ExitStack() as stack:
                    if mode=="pixels":
                        for name in ("vision.infer","matching.person_area"):
                            stack.enter_context(patch(name,side_effect=OSError))
                    with contextlib.redirect_stdout(io.StringIO()) as log:
                        selection = {}
                        key = next(iter(c.recommend(src,None,selection,rich=True,finish=True)))
                fields = dict(word.split("=",1) for word in log.getvalue().split() if "=" in word)
                scene,det = fields["scene"],fields["detector"]
                if det != ("pixels" if mode=="pixels" else "yolox+yunet"):
                    raise RuntimeError((p,mode,det))
                expected = labels.get(p.name,EXTRA.get(p.name))
                if expected and scene not in expected:
                    misses.append((mode,p.name,scene,expected))
                # The fallback render must not re-enable the face model after the
                # simulated detector outage used during candidate selection.
                hints=()
                if key=="film_grit" and mode=="model":
                    from protection import print_body_hints
                    hints,available=print_body_hints(src,selection)
                    if not available:
                        raise RuntimeError((p,"missing body detector"))
                photo = c.grade(src,key,finish=True,rich=True,skin_hints=hints,subject_mask=selection.get("mask"),
                                faces=() if mode=="pixels" else None, face_unavailable=mode=="pixels")
                writer.writerow([p.stem,mode,scene,key,det,*[v for pair in zip(stats(src),stats(photo)) for v in pair]])
                stream.flush()
                photo.save(out/f"{p.stem}-{mode}.png")
                x,y=i%8*120,i//8*108
                thumb=photo.copy()
                thumb.thumbnail((118,80))
                board.paste(thumb,(x,y))
                ImageDraw.Draw(board).text((x,y+80),p.stem+"\n"+key)
    for mode,board in boards.items():
        board.save(out/(mode+".jpg"),quality=94)
    if misses:
        raise SystemExit(str(misses))
    print(f"PASS each mode n={len(paths)} labels={len(labels)} extra={len(EXTRA)}")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("out",type=Path)
    replay(**vars(parser.parse_args()))
