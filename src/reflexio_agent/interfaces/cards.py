"""Web and plain-text views of a validated answer card."""

from html import escape


def render_card(card, *, html):
    output = []
    title = card["title"]
    output.append(f"<h3>{escape(title)}</h3>" if html else title)
    for block in card["blocks"]:
        kind = block["type"]
        prefix = block["icon"] + " " if "icon" in block else ""
        label = prefix + (block["text"] if kind in ("heading", "text") else block["label"])
        if kind == "chart":
            output.append(f"<h4>{escape(label)}</h4>" if html else label)
            maximum = max(p["value"] for p in block["points"]) or 1
            for point in block["points"]:
                name, value = point["label"], point["value"]
                output.append(
                    f'<div class="answer-bar"><span>{escape(name)}</span>'
                    f'<progress aria-hidden="true" max="{maximum}" value="{value}"></progress>'
                    f"<b>{value}</b></div>"
                    if html
                    else f"  {name}: {value}"
                )
        elif kind in ("metric", "row"):
            value = block["value"]
            output.append(
                f'<div class="answer-{kind}"><span>{escape(label)}</span>'
                f"<strong>{escape(value)}</strong></div>"
                if html
                else f"{label}: {value}"
            )
        else:
            tag = "h4" if kind == "heading" else "p"
            output.append(f"<{tag}>{escape(label)}</{tag}>" if html else label)
    return "\n".join(output)
