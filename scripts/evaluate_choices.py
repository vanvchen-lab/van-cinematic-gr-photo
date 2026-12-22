"""Compare independent user choices to saved, blind decision records."""
import argparse
import json
import re
from pathlib import Path
from preferences import choices
from recipes import PHOTO_RECIPES


def index(rows):
    data={}
    for row in rows:
        key=row.get("sha256","")
        if not isinstance(key,str) or not re.fullmatch("[0-9a-f]{64}",key) or key in data:
            raise ValueError("need a unique original sha256 per record")
        data[key]=row
    return data


def evaluate(labels, predictions, training=()):
    if any(r.get("prediction") or "top3" in r for r in [*labels,*training]):
        raise ValueError("predictions are not confirmed choices")
    truth, decisions = index(labels), index(predictions)
    if not truth or truth.keys()!=decisions.keys():
        raise ValueError("need identical nonempty sets of independent photos")
    if truth.keys() & index(training).keys():
        raise ValueError("evaluation photos also used in preferences")
    one=three=0
    for key,row in truth.items():
        record=decisions[key]
        top=record.get("top3")
        if (not isinstance(top,list) or len(top)!=3 or not all(k in PHOTO_RECIPES for k in top)
                or len(set(top))!=3 or top[0]!=record["recipe"]):
            raise ValueError("invalid decision top3")
        one+=row["recipe"]==top[0]
        three+=row["recipe"] in top
    return dict(n=len(truth),top1=one,top3=three,top1_rate=one/len(truth),top3_rate=three/len(truth))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels",type=Path)
    parser.add_argument("predictions",type=Path)
    parser.add_argument("--preferences",type=Path)
    args=parser.parse_args()
    try:
        print(json.dumps(evaluate(choices(args.labels),choices(args.predictions),choices(args.preferences))))
    except (OSError,ValueError) as exc:
        parser.error(str(exc))
