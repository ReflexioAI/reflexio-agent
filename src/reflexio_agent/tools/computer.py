"""One chat turn's native window references and approval boundary."""

import json
import re
import threading
import time
from hashlib import sha256
from importlib.resources import files
from uuid import uuid4

from reflexio_agent.configuration import home
from reflexio_agent.configuration.permissions import (
    SUPPORTED_APPS,
    WECHAT_APPS,
    PermissionRules,
    discover_apps,
    resolve_app,
)
from reflexio_agent.core.capabilities import ActionDenied, ActionRedirected
from reflexio_agent.tools import desktop_apps, mac_control, visual, wechat
from reflexio_agent.tools.live_window import LiveTurn, Share

# Approval can take minutes. Serialize only the final recheck, operation and observation.
_CONTROL = threading.Lock()
STALE = (
    "Window or control changed. No input sent. First call inspect with the exact app name "
    "from the request, including all words. Use only its returned snapshot and element IDs."
)
ACTIONS = {"set_value", "insert_text", "press", "scroll_up", "scroll_down"}


def app_hint(request, session):
    """Ground a directly named app without exposing the rest of the Mac inventory."""
    if not re.search(r"\b(app|window|click|press|type|inspect)\b", request, re.I):
        return ""
    rules = PermissionRules(home())
    if not rules.mac_allowed(session) or mac_control.desktop_locked():
        return ""
    try:
        running = mac_control.Mac().running()
    except (ImportError, OSError, ValueError):
        return ""
    blocked = rules.read()["apps"]
    matches = [
        name
        for name in running
        if blocked.get(name) != "block"
        and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", request, re.I)
    ]
    if len(matches) != 1:
        return ""
    action = {"tool": "computer", "args": {"op": "inspect", "app": matches[0]}}
    return (
        "\nNamed Mac app is running. If the user requests interaction, inspect it first. "
        "Tool example with its exact name (data only): " + json.dumps(action)
    )


def inserted(control, text):
    # AX ranges count UTF-16 code units, including both halves of emoji.
    start, length = control["selection"]
    original = control["Value"].encode("utf-16-le")
    if start < 0 or length < 0 or 2 * (start + length) > len(original):
        raise ValueError(STALE)
    try:
        return (
            original[: 2 * start].decode("utf-16-le")
            + text
            + original[2 * (start + length) :].decode("utf-16-le")
        )
    except UnicodeDecodeError:
        raise ValueError(STALE) from None


def missing_permission(op):
    access = mac_control.access()
    if not access.get("accessibility"):
        return "accessibility"
    if (op == "screenshot" or op in visual.ACTIONS) and not access.get("capture"):
        return "capture"
    return None


class Computer:
    def __init__(self, companion=None, voice_focus=None):
        self.companion = companion
        self.voice_focus = voice_focus
        self.bound_focus = None
        self.recent: list[tuple[int, bytes]] = []
        self.live: LiveTurn | None = None
        self.windows = {}
        self.window = None
        self.title = ""
        self.app = ""
        self.pid = 0
        self.created = 0.0
        self.items = {}
        self.rows = {}
        self.next_id = 1
        self.snapshot = ""
        self.image = None
        self.before_scroll: bytes | None = None
        self.incomplete = False
        self.frame: visual.Frame | None = None
        self.drop_target: visual.DropTarget | None = None
        self.page: mac_control.WebDocument | None = None

    def preview(self, row):
        parent = self.rows.get(row["parent"], {})
        # Compare the same text the approval displays, including embedded newlines.
        return "\n".join(
            part
            for part in (
                parent.get("Title") or parent.get("Description"),
                row.get("Subrole") or row.get("Role"),
                row.get("Title"),
                row.get("Description"),
                row.get("Value"),
            )
            if part
        )

    def require_unique(self, control):
        preview = self.preview(control)
        if self.incomplete and self.companion and not self.page and self.app not in WECHAT_APPS:
            raise ValueError(
                "Incomplete controls. No input sent. Use a fresh screenshot of this window "
                "with focus:true and act on the verified visual target."
            )
        if self.incomplete or sum(self.preview(r) == preview for r in self.rows.values()) != 1:
            raise ValueError("Ambiguous or incomplete window. Ask the user to handle the control.")

    @staticmethod
    def dialog_text(rows):
        # Questions often sit outside the button group. Compare all static labels in
        # the window that we already read, including text too long to send for review.
        return [
            (sibling["parent"], text)
            for sibling in rows.values()
            if sibling.get("Role") == "AXStaticText"
            if (text := sibling.get("Value") or sibling.get("Title") or sibling.get("Description"))
        ]

    def control_target(self, row, op):
        """Only the inspected tree supplies evidence. Never trust tool-supplied labels."""
        target = {
            "control": self.preview(row),
            "role": row.get("Subrole") or row.get("Role"),
            "label": row.get("Title") or row.get("Description"),
        }
        parent = self.rows.get(row["parent"], {})
        groups = []
        ancestor = parent
        while ancestor:
            group = ancestor.get("Title") or ancestor.get("Description")
            if group and group != self.title:
                groups.append(group)
            ancestor = self.rows.get(ancestor["parent"], {})
        if groups:
            target["container"] = " › ".join(reversed(groups))
        if row.get("Title") and row.get("Description"):
            target["description"] = row["Description"]
        if (
            target["label"]
            and sum(
                (sibling.get("Title") or sibling.get("Description") or "").casefold()
                == target["label"].casefold()
                for sibling in self.rows.values()
            )
            > 1
        ):
            target["ambiguous"] = True
        if op in ("press", "set_value", "insert_text"):
            # Keep large documents local, but still check them for changes before dispatch.
            labels = self.dialog_text(self.rows)
            context = [text for _, text in labels]
            if len(context) <= 6 and sum(map(len, context)) <= 600:
                target["context"] = context
            # AppKit sometimes places an unnamed button row directly below the
            # window. A question from a different group cannot authorize this row.
            scope = {row["parent"]}
            if (
                op == "press"
                and parent.get("Role") == "AXGroup"
                and not groups
                and self.rows.get(parent["parent"], {}).get("Role") == "AXWindow"
            ):
                scope.add(parent["parent"])
            if any(owner not in scope and text != self.title for owner, text in labels):
                target["ambiguous"] = True
        if op == "insert_text":
            target["selection"] = row["selection"]
        return target

    @property
    def focused(self):
        focus = self.bound_focus
        if focus and (focus.pid, focus.window) == (self.pid, self.window):
            return focus
        return None

    def execute(self, args: dict, approve, check, show_frame=None, *, review=None) -> dict:
        op = args["op"]
        self.image = None
        self.recent = []
        self.before_scroll = None
        if op == "help":
            return {"guide": files("reflexio_agent.tools").joinpath("computer.md").read_text()}
        single_window = False
        focus = None
        if op == "inspect" and "app" not in args and "window" not in args:
            focus = self.voice_focus
            if not self.companion or self.live or not focus:
                raise ValueError("No voice target. Ask which app to use.")
            args = {**args, "app": focus.app}
        if op == "inspect" and "window" not in args and isinstance(args.get("app"), str):
            # The ordinary window listing still performs all app and sharing checks.
            choices = self.execute(
                {"op": "windows", "app": args["app"]}, approve, check, review=review
            )["windows"]
            if focus:
                choices = {
                    k: title
                    for k, title in choices.items()
                    if self.windows[k][1:3] == (focus.pid, focus.window)
                }
                if not choices:
                    raise InterruptedError(STALE)
            if len(choices) != 1:
                return {
                    "windows": choices,
                    "next": "Choose the requested window by ID and inspect it.",
                }
            # Only a fresh, unfiltered app lookup can prove the destination is unique.
            single_window = not focus and not self.live
            args = {**args, "window": next(iter(choices))}
        if op == "watch" or "watch_ms" in args:
            ms = args.get("watch_ms")
            if (
                (not self.live and not self.companion)
                or op not in ("click", "drag", "watch")
                or type(ms) is not int
                or not 250 <= ms <= 5000
            ):
                raise ValueError(
                    "Use watch_ms from 250 to 5000 on a Companion or shared window click or drag."
                )
            if op == "watch":
                if not self.live:
                    raise ValueError("Watching without a gesture requires window sharing.")
                self.frame = None
                self.snapshot = ""
                self.live.watch(ms, check)
                return {"watched_ms": ms}
        if op not in ACTIONS | visual.ACTIONS | {
            "apps",
            "dock_click",
            "windows",
            "inspect",
            "wait",
            "raise",
            "screenshot",
        }:
            raise ValueError("Unknown computer operation. Use help.")
        details: dict = {"operation": op}
        frame, self.frame = self.frame, None
        destination, self.drop_target = self.drop_target, None
        dock_target = None
        if self.live and op == "screenshot" and "snapshot" not in args and "window" not in args:
            share = self.live.share
            self.windows["shared"] = (share.app, share.pid, share.window, share.title)
            args = {**args, "window": "shared"}
        direct = op == "screenshot" and "window" in args
        mark_drop = args.get("drop_target") is True
        if mark_drop and (self.live or not direct or args.get("focus")):
            raise ValueError("Use a window screenshot without focus or window sharing.")
        if direct:
            selected = self.windows.get(args["window"])
            if not selected or selected[0] in WECHAT_APPS or (mark_drop and not selected[3]):
                raise ValueError("List windows and choose a supported window ID.")
            if "app" in args and args["app"] != selected[0]:
                raise ValueError("Use just the window ID returned by windows.")
            details.update(app=selected[0], window=selected[3])
        elif op in visual.ACTIONS:
            if op == "click" and self.snapshot and args.get("frame") == self.snapshot:
                raise ValueError(
                    "No click sent. This is a control snapshot, not a picture. "
                    "Use press with this snapshot and the requested element ID."
                )
            if not frame or frame.token != args.get("frame"):
                raise ValueError(visual.STALE)
            if "point_1000" in args:
                args = frame.resolve_click(args)
            if op == "drag_between" and (
                self.live or not destination or destination.frame.token != args.get("to_frame")
            ):
                raise ValueError("Take a drop target screenshot, then a fresh source screenshot.")
            details.update(app=self.app, window=self.title, requires_grant=True)
        elif op == "dock_click":
            if self.live:
                raise ValueError("Stop window sharing before clicking the Dock.")
            dock_target = desktop_apps.resolve_target(args["app"])
            details["app"] = dock_target[0]
        elif op in {"inspect", "windows"}:
            selected = self.windows.get(args.get("window", "")) if op == "inspect" else None
            app = args.get("app", selected[0] if selected else None)
            if not isinstance(app, str):
                raise ValueError("Choose a supported Mac app.")
            if app not in SUPPORTED_APPS:
                app = resolve_app(app, discover_apps())
            details["app"] = app
            if op == "inspect":
                if not selected or selected[0] != app:
                    raise ValueError("List windows and choose a current window ID.")
                details["window"] = selected[3]
        elif op != "apps":
            if not self.snapshot or args.get("snapshot") != self.snapshot:
                raise ValueError(STALE)
            details.update(app=self.app, window=self.title)
        if self.live and op != "apps" and details["app"] != self.live.share.app:
            raise ValueError("Use the selected window only.")
        if op in ACTIONS:
            index = args["element"]
            if type(index) is not int or index not in self.rows:
                raise ValueError(STALE)
            control = self.rows[index]
            details["control"] = control
            if op == "press":
                if not (
                    control.get("Title")
                    or control.get("Description")
                    or control.get("Subrole")
                    in {"AXCloseButton", "AXMinimizeButton", "AXZoomButton", "AXFullScreenButton"}
                ):
                    raise ValueError(
                        "Cannot identify an unlabeled control. Ask the user to press it."
                    )
            parent = self.rows.get(control["parent"], {})
            details["container"] = parent.get("Title") or parent.get("Description")
            if op == "insert_text" and (
                "selection" not in self.rows[index] or "Value" not in self.rows[index]
            ):
                raise ValueError("Selection unavailable. Inspect a text field first.")
            if (
                op in {"set_value", "insert_text"}
                and self.focused
                and self.items[index] != self.focused.field
            ):
                raise ValueError("Not the focused field. Ask which field to edit.")
            if self.rows[index].get("shortened"):
                raise ValueError(
                    "Control contents are truncated. Ask the user to edit it manually."
                )
            self.require_unique(control)
        expected = None
        if op in {"set_value", "insert_text"}:
            if "Value" not in details["control"]:
                raise ValueError("Cannot replace unreadable contents.")
            value = args["value"]
            if not isinstance(value, str) or len(value) > 4000:
                raise ValueError("Provide up to 4000 characters.")
            details["value"] = value
            expected = inserted(details["control"], value) if op == "insert_text" else value
        query = args.get("query", "")
        if not isinstance(query, str) or (op == "wait" and not query.strip()):
            raise ValueError("Provide query text.")
        if op == "inspect" and details["app"] in WECHAT_APPS:
            if not query.strip():
                raise ValueError("Provide the exact WeChat conversation name as query.")
            page = args.get("page", "")
            if page not in ("", "older", "newer"):
                raise ValueError("Use older or newer.")
            details["operation"] = page or "conversation"
        if query:
            details["query"] = query
        if (
            show_frame
            and op in ACTIONS | {"inspect", "wait", "raise"}
            and details["app"] not in WECHAT_APPS
            and not missing_permission("screenshot")
        ):
            details["can_preview"] = True
        missing = missing_permission(op)
        if missing:
            details["permission"] = missing
        # The local approval supplies a guard that rechecks app blocks and cancellation.
        check = approve("computer", details, None) or check
        check()
        pair = direct and destination is not None and not args.get("focus") and not mark_drop
        if op == "drag_between" or pair:
            assert destination
            drop_check = (
                approve(
                    "computer",
                    dict(details, app=destination.app, window=destination.title),
                    None,
                )
                or check
            )
            source_check = check

            def check_both():
                source_check()
                drop_check()

            check = check_both
        page = None
        prompted = False
        if "window" in details and details["app"] in mac_control.BROWSERS:
            if mark_drop or pair or op == "drag_between":
                raise ValueError("Cross-window dragging is unavailable for browser pages.")
            mac = mac_control.Mac()
            page = (
                mac_control.WebDocument(mac, self.windows[args["window"]][2])
                if direct or op == "inspect"
                else self.page
            )
            if not page:
                raise ValueError(STALE)
            details["site"] = page.site
            app_check = check
            site_check = approve("website", page.site, None)

            def check_page():
                app_check()
                if not site_check:
                    raise ValueError("Website access requires approval.")
                site_prompted = site_check() is True
                page.check(mac)
                return site_prompted

            check = check_page
            prompted = check_page()
        reviewed_control = None
        if review:
            target = {key: details[key] for key in ("app", "window", "site") if key in details}
            if single_window:
                target["single_window"] = True
            if "control" in details:
                reviewed_control = self.control_target(details["control"], op)
                target.update(reviewed_control)
                if op == "insert_text":
                    target["new_value"] = expected
            if op == "drag_between" and destination:
                target["destination"] = (destination.app, destination.title)
            prompted = review("computer", args, target) is True or prompted
        prompted = prompted and op in {"inspect", "set_value", "insert_text", "press"}
        with _CONTROL:
            check()
            if missing := missing_permission(op):
                label = "Accessibility" if missing == "accessibility" else "Screen Recording"
                raise ValueError(
                    f"macOS {label} access is still missing. No operation ran. "
                    "Stop and ask the user to retry after enabling this permission."
                )
            mac = mac_control.Mac()
            # A different tab can have the same URL and title after the user reviews.
            if page:
                page.check(mac, active=True)
            if dock_target is not None:
                self.snapshot = ""
                self.windows.clear()
                return visual.click_dock(mac, dock_target, check)
            running = mac.running()
            if op == "apps":
                return {"apps": [self.live.share.app] if self.live else list(running)}
            app = details["app"]
            if app not in running:
                raise ValueError("App unavailable. Check running apps.")
            pid = running[app]
            windows = mac.windows(pid)
            if self.live:
                selected = self.live.share
                selected.check()
                if pid != selected.pid or selected.window not in windows:
                    raise InterruptedError(STALE)
                windows = [selected.window]
            if op == "windows":
                self.windows = {
                    uuid4().hex[:10]: (app, pid, w, mac.get(w, "Title")) for w in windows
                }
                self.drop_target = destination
                return {"windows": {key: entry[3] for key, entry in self.windows.items()}}

            def observed(result):
                if show_frame and details.get("can_preview") and details.get("preview"):
                    # A preview is optional. Never retry a delivered action if capture fails.
                    try:
                        self.validate_window(mac, check)
                        frame = mac.capture(pid, self.window)
                        self.validate_window(mac, check)
                    except (ActionDenied, InterruptedError):
                        raise
                    except Exception:
                        frame = b""
                    show_frame(app, op, frame)
                return result

            if op == "inspect" or direct:
                _, owner, window, title = self.windows[args["window"]]
                if single_window and len(windows) != 1:
                    raise ValueError(STALE)
                if owner != pid or window not in windows or mac.get(window, "Title") != title:
                    raise ValueError(STALE)
                self.items, self.rows = {}, {}
                self.snapshot = ""
                self.app, self.pid, self.window, self.title = app, pid, window, title
                if focus:
                    self.bound_focus = focus
                focus = self.focused
                if focus:
                    focus.verify(mac, prompted=prompted)
                self.page = page
                if page and not direct and app not in {"Safari", "Safari Technology Preview"}:
                    mac.request_web_controls(pid)
                if direct:
                    if (self.live or self.companion) and args.get("focus") == "mouse":
                        app_ref = mac.ax.AXUIElementCreateApplication(pid)
                        if (
                            not mac.get(app_ref, "Frontmost")
                            or mac.get(app_ref, "FocusedWindow") != window
                        ):
                            source, _ = visual.Frame.capture(mac, pid, window, check)
                            source.activate(mac, pid, window, check, self.live)
                            if self.live:
                                self.live.pointer_changed()
                            time.sleep(0.3)
                    if args.get("focus") is True:
                        if self.live:
                            self.live.verify()
                        check()
                        mac.bring_forward(pid, window)
                        if self.live:
                            self.live.pointer_changed()
                        time.sleep(0.3)
                    result = self.capture(mac, check, show_frame)
                    if mark_drop:
                        assert self.frame and title
                        self.drop_target = visual.DropTarget(
                            app, pid, window, title, self.created, self.frame
                        )
                        self.frame = None
                    elif pair and destination and self.frame:
                        self.pair_frames(destination, result)
                    return result
                if app in WECHAT_APPS:
                    result = wechat.read(
                        mac,
                        pid,
                        window,
                        query,
                        check,
                        args.get("page", ""),
                        args.get("dates_only") is True,
                    )
                    self.validate_window(mac, check)
                    return result
                state = self.observe(mac, check, query)
                if not self.incomplete and any(
                    row.get("Role") in ("AXButton", "AXCheckBox") and not row.get("Subrole")
                    for row in state["elements"].values()
                ):
                    state["next"] = (
                        "Write via set_value or insert_text. For buttons use press with this "
                        "snapshot and the integer element ID. This is not a screenshot frame."
                    )
                if self.companion:
                    # Keep the target and next step in the preview even when the
                    # context budget moves the full control list out of the turn.
                    elements = state.pop("elements")
                    state.update(app=app, window=args["window"])
                    if self.incomplete and not page and not focus:
                        state["next"] = (
                            "For input, use screenshot with this window ID and focus:true. "
                            "This partial list cannot verify a control. Check the image first."
                        )
                    if focus:
                        focus.verify(mac, prompted=prompted)
                        state["focused"] = next(
                            (i for i, item in self.items.items() if item == focus.field),
                            None,
                        )
                        if state["focused"] is None or self.incomplete:
                            state["next"] = (
                                "Inspect this document visually before answering or editing. "
                                "Use screenshot with this window ID. Verify before typing."
                            )
                            if not query and state["focused"] is None and self.incomplete:
                                # Partial, unrelated controls cannot identify the target.
                                elements = {}
                    state["elements"] = elements
                return observed(state)
            if (
                pid != self.pid
                or self.window not in windows
                or time.monotonic() - self.created > 120
                or mac.get(self.window, "Title") != self.title
            ):
                raise ValueError(STALE)
            check()
            if op == "screenshot":
                return self.capture(mac, check, show_frame)
            if op in visual.ACTIONS:
                assert frame is not None
                if self.focused:
                    self.focused.verify(mac)
                self.snapshot = ""
                result = {"delivered": True, "verification": "unverified"}
                # Only the window of this already-authorized gesture. This is
                # local to the call, never registered as an ongoing share.
                gesture = self.live
                if self.companion and (op == "batch" or "watch_ms" in args):
                    share = Share(
                        mac, self.companion, self.app, pid, self.window, frame.identity, self.title
                    )
                    share.expiry = time.monotonic() + 10
                    gesture = LiveTurn(share)
                    gesture.revision = sha256(frame.image).hexdigest()
                try:
                    if op == "batch":
                        actions = args.get("actions", [])
                        count = frame.batch(mac, pid, self.window, actions, check, gesture)
                        result["completed"] = count
                        if count != len(actions):
                            result["reason"] = (
                                "Batch stopped early. Check the window before continuing."
                            )
                    else:
                        frame.perform(mac, pid, self.window, args, check, self.live, destination)
                except visual.ChangedPixels:
                    if op == "drag_between":
                        assert destination
                        destination.refresh(mac, check)
                        result = self.capture(mac, check, show_frame, previous=frame)
                        self.pair_frames(destination, result)
                        return dict(
                            result, delivered=False, reason="Window changed. Recheck both images."
                        )
                    return {
                        "delivered": False,
                        "reason": "Screen changed. Decide again using this image.",
                        **self.capture(mac, check, show_frame, previous=frame),
                    }
                if self.focused:
                    self.bound_focus = self.voice_focus = None
                if self.live and op in visual.POINTER | {"batch"}:
                    self.live.pointer_changed()
                if gesture and "watch_ms" in args:
                    if self.live:
                        gesture.watch(args["watch_ms"], check)
                    else:
                        with gesture.tracking():
                            gesture.watch(args["watch_ms"], check)
                            self.recent = gesture.views(False, 4)[:-1]
                        check()
                    result["watched_ms"] = args["watch_ms"]
                else:
                    time.sleep(0.15)
                try:
                    if op == "drag_between":
                        # Check the effect in the recipient. A source selection
                        # change does not establish whether the drop succeeded.
                        assert destination
                        self.windows.clear()
                        self.app, self.pid = destination.app, destination.pid
                        self.window, self.title = destination.window, destination.title
                        frame = destination.frame
                        if mac.running().get(self.app) != self.pid:
                            raise ValueError(STALE)
                    result.update(self.capture(mac, check, show_frame, previous=frame))
                    if (
                        op == "scroll"
                        and not self.live
                        and result["screen_changed"]
                        and self.frame
                        and self.frame.identity == frame.identity
                        and self.frame.user_input == frame.user_input
                    ):
                        # The view that just left the screen is evidence only.
                        # Retain no extra action token or scroll history.
                        self.before_scroll = frame.image
                except ActionDenied:
                    raise
                except ActionRedirected as exc:
                    result["observation_error"] = f"Input sent. Do not repeat it. {exc}"
                except InterruptedError:
                    raise
                except (ValueError, OSError):
                    result["observation_error"] = (
                        "Input sent. Do not repeat it. List windows again and verify the result "
                        "with a fresh screenshot of the intended window."
                    )
                    if self.companion and not self.live and not page and op != "drag_between":
                        self.refresh_window(mac, check, result)
                return result
            if op == "wait":
                deadline = time.monotonic() + 5
                while True:
                    state = self.observe(mac, check, query, until=deadline)
                    if state["elements"] or time.monotonic() >= deadline:
                        return observed({**state, "matched": bool(state["elements"])})
                    time.sleep(0.2)
                    if time.monotonic() >= deadline:
                        self.validate_window(mac, check)
                        return observed({**state, "matched": False})
            item = self.window
            if op in ACTIONS:
                index = args["element"]
                item = self.items[index]
                # Refresh the tree under the lock to catch recycled controls and new duplicates.
                approved = self.rows
                self.observe(mac, check, "")
                if index not in self.rows or mac.get(item, "Window") != self.window:
                    raise ValueError(STALE)
                self.require_unique(self.rows[index])
                if (
                    review
                    and op in ("press", "set_value", "insert_text")
                    and self.dialog_text(approved) != self.dialog_text(self.rows)
                ):
                    raise ValueError(STALE)
                if review and self.control_target(self.rows[index], op) != reviewed_control:
                    raise ValueError(STALE)
                if mac.get(item, "Enabled") is False:
                    raise ValueError(STALE)
                if page and op == "press" and "AXPress" not in (mac.actions(item) or []):
                    raise ValueError("Button does not support a native press. No input sent.")
                # The refresh can take seconds. Re-read the live path just before delivery.
                ancestor = index
                while ancestor is not None:
                    old = approved[ancestor]
                    if self.rows.get(ancestor) != old:
                        raise ValueError(STALE)
                    current = self.items[ancestor]
                    parent = old["parent"]
                    if parent is not None and mac.get(current, "Parent") != self.items[parent]:
                        raise ValueError(STALE)
                    if self.describe(mac, current) != {
                        k: v for k, v in old.items() if k != "parent"
                    }:
                        raise ValueError(STALE)
                    ancestor = parent
                check()
            else:
                self.validate_window(mac, check)
            self.snapshot = ""
            if self.live:
                self.live.verify()
                check()
            if page:
                page.check(mac, active=True)
                check()
            if self.focused:
                self.focused.verify(mac, prompted=prompted)
                check()
            # Chromium can accept AXSelectedText without inserting anything.
            # Only use AXValue when the verified selection spans the entire
            # field (including an empty field). Never retry an uncertain edit.
            whole_field = page and op == "insert_text" and expected == args["value"]
            mac.act(item, "set_value" if whole_field else op, args.get("value"))
            if self.focused:
                self.bound_focus = self.voice_focus = None
            result = {"delivered": True, "verification": "unverified"}
            try:
                if expected is not None:
                    actual = mac.get(item, "Value")
                    if page:
                        # A browser may acknowledge the write before its AX
                        # tree updates. Poll only while the old value remains.
                        for delay in (0.05, 0.15, 0.3):
                            if actual == expected or actual != details["control"]["Value"]:
                                break
                            time.sleep(delay)
                            check()
                            page.check(mac, active=True)
                            actual = mac.get(item, "Value")
                    if actual is not None:
                        result["verification"] = (
                            "verified" if actual == expected else "value_mismatch"
                        )
                # Browser dispatch is asynchronous. Retry only the observation.
                state = self.observe(mac, check, "", diff=True)
                if page and op == "press":
                    for delay in (0.15, 0.25, 0.4):
                        if state.get("changes") != {} or state.get("truncated"):
                            break
                        time.sleep(delay)
                        state = self.observe(mac, check, "", diff=True)
                result.update(state)
                if op == "press":
                    result["next"] = (
                        "Press delivered. Check the observed changes for the requested result. "
                        "If complete, answer now. Verify via inspect, never another press."
                    )
            except ActionDenied:
                raise
            except ValueError:
                result["observation_error"] = "Action sent. Inspect the outcome before retrying."
            return observed(result)

    def refresh_window(self, mac, check, result):
        # A new document or even typing its name may change the title. Offer a
        # fresh reference for observation only. Never retarget an input frame.
        try:
            check()
            if mac.running().get(self.app) != self.pid or self.window not in mac.windows(self.pid):
                return
            title = mac.get(self.window, "Title")
        except ActionDenied:
            raise
        except ActionRedirected as exc:
            result["observation_error"] = f"Input sent. Do not repeat it. {exc}"
            return
        except InterruptedError:
            raise
        except (ValueError, OSError):
            return
        if title and title != self.title:
            key = uuid4().hex[:10]
            self.windows = {key: (self.app, self.pid, self.window, title)}
            result.update(
                window=key,
                title=title,
                observation_error=(
                    "Input sent. Title changed. If this is the intended document, use screenshot "
                    "with this window ID to verify the result and continue. Do not repeat input."
                ),
            )

    def pair_frames(self, destination, result):
        assert self.frame
        destination.check_age()
        self.drop_target = destination
        src = self.frame.identity[1]
        dest = destination.frame.identity[1]
        result.update(
            to_frame=destination.frame.token,
            source_in_destination=[
                src["X"] - dest["X"],
                src["Y"] - dest["Y"],
                src["Width"],
                src["Height"],
            ],
            next="Use drag_between now. The source covers this x,y,width,height "
            "rectangle in the destination. Listing windows invalidates the frame.",
        )

    def capture(self, mac, check, show_frame, previous=None):
        def validate():
            self.validate_window(mac, check)

        frame, image = visual.Frame.capture(mac, self.pid, self.window, validate)
        self.frame = frame
        self.created = time.monotonic()
        if not self.live:
            self.image = image
            if show_frame:
                bounds = frame.identity[1]
                show_frame(
                    self.app,
                    "screenshot",
                    image,
                    [bounds[k] for k in ("X", "Y", "Width", "Height")],
                )
        result = {"captured": self.title, **frame.describe()}
        if self.companion and not self.live and not self.page:
            if caret := frame.caret_hint(mac, self.window):
                result["caret"] = caret
        if previous:
            result["screen_changed"] = frame.image != previous.image
        return result

    def describe(self, mac, item):
        subrole = mac.get(item, "Subrole")
        if subrole == "AXSecureTextField":
            return None
        row = {"Subrole": subrole} if subrole else {}
        for key in ("Role", "Title", "Description", "Value"):
            value = mac.get(item, key)
            if isinstance(value, (str, int, float)):
                if len(str(value)) > 4000:
                    row["shortened"] = True
                row[key] = str(value)[:4000]
        if row.get("Role") in {"AXTextArea", "AXTextField", "AXComboBox"}:
            selection = mac.selection(item)
            if selection is not None:
                row["selection"] = selection
        return row

    def validate_window(self, mac, check):
        check()
        if self.window not in mac.windows(self.pid) or mac.get(self.window, "Title") != self.title:
            self.snapshot = ""
            raise ValueError(STALE)

    def observe(self, mac, check, query, diff=False, until=float("inf")):
        self.validate_window(mac, check)
        previous = {item: index for index, item in self.items.items()}
        items, rows = {}, {}
        visited = set()
        root = self.page.root if self.page else self.window
        pending: list[tuple[object, int | None]] = [(root, None)]
        deadline = min(until, time.monotonic() + 4)
        size = 0
        clipped = False
        while pending and len(items) < 200 and size < 20000 and time.monotonic() < deadline:
            check()
            item, parent = pending.pop()
            if item in visited:
                continue
            visited.add(item)
            if self.page and item != root and mac.get(item, "Role") == "AXWebArea":
                continue  # Embedded documents require their own site approval.
            row = self.describe(mac, item)
            if not row:
                continue
            index = previous.get(item)
            if index is None:
                index = self.next_id
                self.next_id += 1
            items[index] = item
            rows[index] = {**row, "parent": parent}
            size += len(str(row))
            children = mac.get(item, "Children") or []
            clipped |= len(children) > 200 or bool(row.get("shortened"))
            pending.extend((child, index) for child in reversed(children[:200]))
        self.validate_window(mac, check)
        if self.page:
            self.page.check(mac, active=True)
        if pending and time.monotonic() >= until:
            return {"snapshot": self.snapshot, "truncated": True, "elements": {}}
        self.created = time.monotonic()
        self.snapshot = uuid4().hex[:12]
        result = {"snapshot": self.snapshot, "truncated": clipped or bool(pending)}
        if self.page:
            result["site"] = self.page.site
        if diff and rows.keys() == self.rows.keys():
            result["changes"] = {i: r for i, r in rows.items() if self.rows[i] != r}
        else:
            result["elements"] = {
                i: r
                for i, r in rows.items()
                if not query
                or any(
                    query.casefold() in str(r.get(k, "")).casefold()
                    for k in ("Value", "Title", "Description")
                )
            }
        self.incomplete = bool(pending) or clipped
        self.items, self.rows = items, rows
        return result
