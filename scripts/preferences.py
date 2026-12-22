"""Optional local feedback: count only explicit choices, bound their influence."""
import json
from collections import Counter
from pathlib import Path
from recipes import PHOTO_RECIPES


def choices(path):
    if not path:
        return []
    path=Path(path)
    if path.stat().st_size>1_000_000:
        raise ValueError("preferences file too large")
    rows=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows,list) or not all(isinstance(row,dict) and
            isinstance(row.get("scene"),str) and row.get("recipe") in PHOTO_RECIPES for row in rows):
        raise ValueError("expected a list of scene/recipe choices")
    if any("sha256" in r and (not isinstance(r["sha256"],str) or len(r["sha256"])!=64
                              or set(r["sha256"])-set("0123456789abcdef")) for r in rows):
        raise ValueError("invalid image sha256")
    if any(r.get("reject") is not None and (r["reject"] not in PHOTO_RECIPES or r["reject"]==r["recipe"]) for r in rows):
        raise ValueError("invalid rejected recipe")
    return rows


def feedback(path):
    rows=choices(path)
    if any(r.get("prediction") or "top3" in r for r in rows):
        raise ValueError("predictions cannot be used as personal choices")
    return rows


def bonuses(scene,rows):
    values=Counter()
    seen=set()
    for i,row in enumerate(reversed(rows)):
        key=row.get("sha256")
        if row["scene"]!=scene or (key and key in seen):
            continue
        if key:
            seen.add(key)
        weight=1.25*(.5**(i/80))
        values[row["recipe"]]+=weight
        if row.get("reject"):
            values[row["reject"]]-=weight
    return {k:max(-5.,min(5.,v)) for k,v in values.items()}


def apply(scores,scene,rows):
    counts=bonuses(scene,rows)
    if not counts:
        return scores
    ranked={k:max(0.,min(100.,v+counts.get(k,0.))) for k,v in scores.items()}
    return dict(sorted(ranked.items(),key=lambda item:-item[1]))
