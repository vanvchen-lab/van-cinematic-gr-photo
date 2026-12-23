

from photo_config import load

_data = load("recipes")
RECIPES = _data["RECIPES"]
LABELS = _data["LABELS"]
DISPLAY_LABELS = _data.get("DISPLAY_LABELS", LABELS)
MONO = tuple(_data["MONO"])
LEGACY = _data["LEGACY"]
_styles = load("brands")


def _rows(key):
    return {name: tuple(values) for name, values in _styles[key].items()}


_keys = "ev sat s teal warm grain lo hi wb_a wb_m".split()
BRANDS = {name:(LABELS[name],zh,*(RECIPES[name][k] for k in _keys))
          for name,zh in _styles["BRANDS"].items()}
RICH = _rows("RICH")
FINISH = _rows("FINISH")
COLOUR_FINISH = _rows("COLOUR_FINISH")
PHOTO_RECIPES = (*RECIPES, "selective")


def recipe_table():
    keys = "ev sat s teal warm grain mid halation tk lo hi hue wb_a wb_m cluster tail".split()
    rows = [["recipe", *keys], ["---"] * (1 + len(keys))]
    for name, params in RECIPES.items():
        rows.append([name, *(f"{params.get(k, 0):.3f}" for k in keys)])
    return "\n".join("| " + " | ".join(row) + " |" for row in rows)
