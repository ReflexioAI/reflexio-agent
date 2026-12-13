"""Read a named WeChat conversation through its macOS accessibility controls."""

import re
import time

STALE = "WeChat changed conversations. Check the open chat before continuing."


def controls(mac, window, check):
    """Find structural controls without collecting unrelated chats or message previews."""
    pending = [window]
    seen = set()
    result = {}
    while pending:
        check()
        item = pending.pop()
        if item in seen:
            continue
        seen.add(item)
        if len(seen) > 300:
            raise ValueError("Cannot identify a unique WeChat conversation.")
        key = mac.get(item, "Identifier")
        if (
            not key
            and mac.get(item, "Role") == "AXTextArea"
            and mac.get(item, "Title") in {"Search", "搜索", "搜尋"}
        ):
            key = "search_field"
        if key in {"search_field", "current_chat_name_label", "chat_message_list", "session_list"}:
            if key in result:
                raise ValueError(STALE)
            result[key] = item
        elif mac.get(item, "Role") not in {"AXList", "AXTextArea", "AXButton"}:
            pending.extend(mac.get(item, "Children") or [])
    return result


def selected(mac, parts, name):
    header = parts.get("current_chat_name_label")
    return header is not None and mac.get(header, "Value") == name


def rows(mac, messages, check, dates_only):
    children = mac.get(messages, "Children") or []
    visible = []
    size = 0
    for index, item in enumerate(children):
        check()
        if mac.get(item, "Identifier") == "virtual_cell" or not mac.visible(messages, item):
            continue
        if dates_only and (mac.get(item, "Identifier") != "" or mac.actions(item) != []):
            continue
        text = mac.get(item, "Title")
        if dates_only and not re.fullmatch(
            r"(?:(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|Yesterday|Today) "
            r"|(?:[0-9]{4}/)?[0-9]{1,2}/[0-9]{1,2} |(?:昨天|今天|(?:星期|周)[一二三四五六日]) ?)"
            r"[0-9]{1,2}:[0-9]{2}(?: [AP]M)?",
            text or "",
        ):
            continue
        if text:
            size += len(text)
            if size > 20000:
                raise ValueError("Visible messages are too large. Reduce the WeChat window size.")
            visible.append({"index": index, "text": text})
    return visible, len(children)


def positions(mac, messages, check):
    # WeChat can prepend history and renumber every row. Track relative motion
    # of overlapping native elements without reading message bodies.
    viewport = mac.frame(messages)
    if viewport is None:
        raise ValueError(STALE)
    offsets = {}
    for item in mac.get(messages, "Children") or []:
        check()
        if mac.get(item, "Identifier") != "virtual_cell" and mac.visible(messages, item):
            frame = mac.frame(item)
            if frame is not None:
                offsets[item] = frame.origin.y - viewport.origin.y
    return offsets


NO_MATCH = "Open the exact chat in WeChat first. No unique visible match."


def search_result(mac, pid, name, check):
    # The search popover is a separate window. History hits can share the
    # exact title, but only conversation rows have a search_item_ identifier.
    def children(parent):
        for child in mac.get(parent, "Children") or []:
            check()
            yield child

    lists = [
        child
        for popup in mac.windows(pid)
        for child in children(popup)
        if mac.get(child, "Identifier") == "search_list"
    ]
    if len(lists) != 1:
        return None
    results = lists[0]
    matches = [
        row for row in children(results) if mac.get(row, "Identifier") == "search_item_" + name
    ]
    if len(matches) > 1:
        raise ValueError(NO_MATCH)
    if matches and mac.get(matches[0], "Title") == name and mac.visible(results, matches[0]):
        return matches[0]
    return None


def search(mac, pid, window, field, name, check):
    def confirm():
        check()
        if not mac.get(field, "Focused") or mac.get(field, "Value") != name:
            raise ValueError(STALE)

    def validate(value):
        check()
        if (
            controls(mac, window, check).get("search_field") != field
            or not mac.visible(window, field)
            or mac.get(field, "Value") != value
            or not mac.get(field, "Focused")
        ):
            raise ValueError("WeChat search changed. Clear Search and try again.")

    if field is None or mac.get(field, "Value") != "" or len(name) > 128 or not name.isprintable():
        raise ValueError(NO_MATCH)
    check()
    mac.bring_forward(pid, window)
    time.sleep(0.3)
    check()
    mac.act(field, "focus", None)
    time.sleep(0.2)
    validate("")
    mac.act(field, "set_value", name)
    try:
        previous = None
        for _ in range(10):
            time.sleep(0.25)
            validate(name)
            row = search_result(mac, pid, name, check)
            if row is not None and row == previous:

                def verify(expected=row):
                    if search_result(mac, pid, name, check) != expected:
                        raise ValueError(STALE)
                    validate(name)
                    check()

                mac.click_result(pid, row, verify, confirm)
                time.sleep(0.3)
                return
            previous = row
        raise ValueError(NO_MATCH)
    finally:
        check()
        if mac.get(field, "Focused") and mac.get(field, "Value") == name:
            mac.act(field, "set_value", "")


def read(mac, pid, window, name, check, page="", dates_only=False):
    parts = controls(mac, window, check)
    if not selected(mac, parts, name):
        if page:
            raise ValueError(STALE)
        sessions = parts.get("session_list")
        items = mac.get(sessions, "Children") if sessions is not None else []
        matches = [
            item
            for item in items or []
            if mac.get(item, "Identifier") == "session_item_" + name and mac.visible(sessions, item)
        ]
        if not matches and sessions is not None:
            search(mac, pid, window, parts.get("search_field"), name, check)
        elif len(matches) == 1:
            check()
            if mac.get(matches[0], "Identifier") != "session_item_" + name or not mac.visible(
                sessions, matches[0]
            ):
                raise ValueError(STALE)
            mac.act(matches[0], "press", None)
        else:
            raise ValueError(NO_MATCH)
        for _ in range(10):
            time.sleep(0.1)
            parts = controls(mac, window, check)
            if selected(mac, parts, name):
                break
    messages = parts.get("chat_message_list")
    if messages is None or not selected(mac, parts, name):
        raise ValueError(STALE)

    def validate():
        current = controls(mac, window, check)
        if not selected(mac, current, name) or messages != current.get("chat_message_list"):
            raise ValueError(STALE)

    validate()
    if page:
        check()
        mac.bring_forward(pid, window)
        time.sleep(0.3)
        before = positions(mac, messages, check)
        mac.scroll_list(pid, messages, page, validate)
        time.sleep(0.45)
        validate()
        after = positions(mac, messages, check)
        direction = 1 if page == "older" else -1
        if not any(
            direction * (after[key] - before[key]) > 1 for key in before.keys() & after.keys()
        ):
            raise ValueError(
                "No visible change after scrolling. The history boundary is unconfirmed."
            )
    visible, count = rows(mac, messages, check, dates_only)
    time.sleep(0.15)
    validate()
    if (visible, count) != rows(mac, messages, check, dates_only):
        raise ValueError("Conversation is updating. Inspect the same chat again.")
    validate()
    return {
        "chat": name,
        "visible_rows": visible,
        "loaded_row_count": count,
        "scope": "Visible date labels only."
        if dates_only
        else "Visible rows only. Check date boundaries. Call records contain no audio.",
    }
