"""Bounded, display-only vocabulary for model-composed answer cards."""

from math import isfinite


def _text(obj, key, limit=300):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{key} must be nonempty text up to {limit} characters.")
    return value.strip()


def _number(obj, key):
    value = obj.get(key)
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or abs(value) > 1e15
        or not isfinite(value)
    ):
        raise ValueError(f"{key} must be a finite number within ±1e15.")
    return value


def present_card(args):
    if not isinstance(args, dict):
        raise ValueError("Card arguments must be an object.")
    title = _text(args, "title", 120)
    blocks = args.get("blocks")
    if not isinstance(blocks, list) or not 1 <= len(blocks) <= 16:
        raise ValueError("Provide 1–16 card blocks.")
    clean = []
    for block in blocks:
        if not isinstance(block, dict):
            raise ValueError("Each card block must be an object.")
        kind = _text(block, "type", 12)
        item: dict = {"type": kind}
        if kind in ("heading", "text"):
            item["text"] = _text(block, "text")
        elif kind in ("metric", "row"):
            item.update(label=_text(block, "label"), value=_text(block, "value"))
        elif kind == "chart":
            points = block.get("points")
            if not isinstance(points, list) or not 1 <= len(points) <= 12:
                raise ValueError("A chart needs 1–12 labeled points.")
            values = []
            for point in points:
                if not isinstance(point, dict):
                    raise ValueError("Each point needs a label and numeric value.")
                value = _number(point, "value")
                if value < 0:
                    raise ValueError("Bar chart values must be nonnegative.")
                values.append({"label": _text(point, "label"), "value": value})
            item.update(label=_text(block, "label"), points=values)
        else:
            raise ValueError("Use heading, text, metric, row, or chart.")
        if "icon" in block:
            item["icon"] = _text(block, "icon", 12)
        clean.append(item)
    return {"type": "answer.card.v1", "title": title, "blocks": clean}


def event_card(event):
    if not isinstance(event, dict) or event.get("tool") != "present_card":
        return None
    data = event.get("result")
    if not isinstance(data, dict) or data.get("type") != "answer.card.v1":
        return None
    try:
        return present_card(data)
    except ValueError:
        return None
