"""Optional local feedback: count only explicit choices, bound their influence."""
import json
from collections import Counter
from pathlib import Path
from recipes import RECIPES, PHOTO_RECIPES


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
    return rows


def apply(scores,scene,rows):
    counts=Counter(row["recipe"] for row in rows if row["scene"]==scene and row["recipe"] in RECIPES)
    if not counts:
        return scores
    ranked={k:min(100.,v+min(5.,counts[k]*1.25)) for k,v in scores.items()}
    return dict(sorted(ranked.items(),key=lambda item:-item[1]))
