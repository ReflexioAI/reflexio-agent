import importlib
import json
import os
import plistlib
import re
import sys
from collections.abc import Iterator
from ipaddress import ip_address
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from filelock import FileLock

from reflexio_agent.configuration.storage import internal

SYSTEM_APPS = ("Calculator", "Calendar", "Notes", "Reminders", "TextEdit")
WECHAT_APPS = ("WeChat", "WeChat 2")
OPTIONAL_APPS = WECHAT_APPS + ("Notion",)
SUPPORTED_APPS = SYSTEM_APPS + OPTIONAL_APPS


def app_path(name):
    directory = "/System/Applications" if name in SYSTEM_APPS else "/Applications"
    return Path(directory) / f"{name}.app"


APP_ROOTS = (
    (
        Path("/Applications"),
        Path("/System/Applications"),
        Path("/System/Library/CoreServices/Applications"),
        Path.home() / "Applications",
    )
    if sys.platform == "darwin"
    else ()
)


def running_bundles() -> Iterator[tuple[Path, Any]]:
    """Regular Mac applications, including those started outside Applications."""
    if not APP_ROOTS or sys.platform != "darwin":
        return
    kit = importlib.import_module("AppKit")
    workspace = kit.NSWorkspace.sharedWorkspace()
    # NSWorkspace's list advances with the main run loop. The HTTP service has
    # no AppKit event loop, so include current window owners and resolve live
    # processes again. Never infer a launch path or an app name from a window.
    quartz = importlib.import_module("Quartz")
    pids = {app.processIdentifier() for app in workspace.runningApplications()}
    windows = quartz.CGWindowListCopyWindowInfo(quartz.kCGWindowListOptionAll, 0)
    pids.update(w["kCGWindowOwnerPID"] for w in windows or () if w.get("kCGWindowLayer") == 0)
    for pid in pids:
        app = kit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if not app or app.isTerminated():
            continue
        if app.activationPolicy() == 0 and (url := app.bundleURL()):
            yield Path(url.path()).resolve(), app


def installed_paths():
    for root in APP_ROOTS:
        if root.is_symlink():
            continue
        for folder, dirs, _ in os.walk(root):
            for entry in list(dirs):
                if entry.startswith("."):
                    dirs.remove(entry)
                elif entry.endswith(".app"):
                    dirs.remove(entry)
                    path = Path(folder) / entry
                    if not path.is_symlink():
                        yield path
                    elif path == Path("/Applications/Safari.app"):
                        # macOS installs Safari as a link into the system cryptex.
                        resolved = path.resolve()
                        if resolved.is_relative_to("/System"):
                            yield resolved


def discover_apps():
    """Index unique app names, never construct a launch path from tool input."""
    paths = set(installed_paths())
    paths.update(path for path, _ in running_bundles())
    apps = {}
    ambiguous = set()
    for path in paths:
        name = path.stem
        if (
            path.suffix != ".app"
            or name in SUPPORTED_APPS
            or not name.isprintable()
            or name != name.strip()
        ):
            continue
        if name in apps:
            ambiguous.add(name)
        apps[name] = path
    return {name: path for name, path in apps.items() if name not in ambiguous}


def resolve_app(name, installed):
    """Speech can join words in app names. Always authorize the canonical app."""
    if name in SUPPORTED_APPS or name in installed:
        return name
    # Accept a bundle filename without ever interpreting a supplied path.
    if name.casefold().endswith(".app"):
        name = name[:-4]
    spoken = name.lower().replace(" ", "")
    matches = [
        app for app in (*SUPPORTED_APPS, *installed) if app.lower().replace(" ", "") == spoken
    ]
    if len(matches) != 1:
        raise ValueError("Choose a supported Mac app.")
    return matches[0]


def bundle_id(path):
    try:
        with (path / "Contents/Info.plist").open("rb") as source:
            info = plistlib.load(source)
        if not isinstance(info, dict):
            return None
        # Finder is the system file manager and uses its own package type.
        if (
            path == Path("/System/Library/CoreServices/Finder.app")
            and info.get("CFBundlePackageType") == "FNDR"
            and info.get("CFBundleIdentifier") == "com.apple.finder"
        ):
            return "com.apple.finder"
        if info.get("CFBundlePackageType") == "APPL":
            value = info.get("CFBundleIdentifier")
            if isinstance(value, str) and value and value != "com.tencent.xinWeChat":
                return value
    except (OSError, ValueError, plistlib.InvalidFileException):
        pass
    return None


def installed_apps():
    known = SYSTEM_APPS + tuple(name for name in OPTIONAL_APPS if app_path(name).is_dir())
    extra = discover_apps()
    return {name: app_path(name) for name in known} | {
        name: extra[name] for name in sorted(extra, key=str.casefold)
    }


SHORTCUTS = {
    "read:location": "Reflexio Read Location",
    "read:health": "Reflexio Read Health",
    "read:finance": "Reflexio Read Finance",
    "update:health": "Reflexio Update Health",
    "update:finance": "Reflexio Update Finance",
}
COLLECTIONS = {
    "contacts": ".vcf",
    "calendar": ".ics",
    "tasks": ".ics",
    "health": ".md",
    "finance": ".md",
}
PERSONAL = {"read:region", "read:location"} | {
    f"{op}:{source}" for source in COLLECTIONS for op in ("read", "update")
}
AUTOMATIC_READS = {
    "read:region": "system",
    "read:location": "browser",
    "read:calendar": "files",
    "read:contacts": "files",
    "read:tasks": "files",
}


def personal_mode(state, key, provider):
    # Before explicit blocks were persisted, an absent key could mean Off.
    mode = state["personal"].get(key)
    eligible = AUTOMATIC_READS.get(key) == provider
    if mode is None:
        if state.get("personal_defaults") != 1:
            return "block"
        return "auto" if eligible else "ask"
    if mode in ("auto", "allow") and not eligible:
        return "ask"
    return mode


RULE_GROUPS = {"sites", "apps", "personal"}
BROWSER_DEFAULTS = {"ask", "allow", "block"}


def website_origin(url):
    if (
        not isinstance(url, str)
        or len(url) > 8192
        or "\\" in url
        or url != url.strip()
        or any(ord(c) < 32 for c in url)
    ):
        raise ValueError("Enter an HTTP or HTTPS website address.")
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or "%" in parsed.netloc
        or any(c.isspace() for c in parsed.netloc)
    ):
        raise ValueError("Enter an HTTP or HTTPS website address without credentials.")
    host = parsed.hostname
    try:
        address = ip_address(host)
    except ValueError:
        if not re.fullmatch(r"[a-z0-9_-]+(?:\.[a-z0-9_-]+)*\.?", host) or re.fullmatch(
            r"(?:\d+|0x[0-9a-f]*)", host.rstrip(".").rsplit(".", 1)[-1]
        ):
            raise ValueError("Use the website's ASCII domain or standard IP address.") from None
    else:
        host = f"[{address.compressed}]" if address.version == 6 else str(address)
    port = parsed.port
    default = 443 if parsed.scheme == "https" else 80
    return f"{parsed.scheme}://{host}" + ("" if port in {None, default} else f":{port}")


DEFAULT_REVIEW_MODE = "automatic"
REVIEW_MODES = ("standard", "observe", DEFAULT_REVIEW_MODE, "ask", "read")


class PermissionRules:
    def __init__(self, root):
        self.path = internal(root, "permissions.json")
        self.lock = FileLock(internal(root, "permissions.json.lock"))

    def read(self):
        try:
            return {"personal": {}, "browser_default": "ask", **json.loads(self.path.read_text())}
        except FileNotFoundError:
            return {
                "sites": {},
                "apps": {},
                "personal": {},
                "browser_default": "ask",
                "personal_defaults": 1,
            }

    def review_policy(self):
        rules = self.read()
        mode = rules.get("review_mode", DEFAULT_REVIEW_MODE)
        return (mode if mode in REVIEW_MODES else "read", rules.get("review_version", 0))

    def review_mode(self):
        return self.review_policy()[0]

    def set_review_mode(self, mode):
        if mode not in REVIEW_MODES:
            raise ValueError("Invalid action review mode.")
        with self.lock:
            rules = self.read()
            if rules.get("review_mode", DEFAULT_REVIEW_MODE) == mode:
                return
            rules["review_version"] = rules.get("review_version", 0) + 1
            rules["review_mode"] = mode
            self._write(rules)

    def mac_grant(self, session):
        """Identify a continuous grant, including approvals saved before IDs existed."""
        rules = self.read()
        if rules.get("mac_all") is True:
            return rules.get("mac_all_id", "legacy-all")
        if session in rules.get("mac_sessions", []):
            return rules.get("mac_session_ids", {}).get(session, "legacy-session")
        return None

    def mac_allowed(self, session):
        return self.mac_grant(session) is not None

    @staticmethod
    def _set_mac_all(rules, enabled):
        if enabled and not rules.get("mac_all"):
            rules["mac_all_id"] = uuid4().hex
        if not enabled:
            rules.pop("mac_all_id", None)
        rules["mac_all"] = enabled
        rules.pop("mac_sessions", None)
        rules.pop("mac_session_ids", None)

    def approve_mac(self, session, app, *, all_sessions):
        with self.lock:
            rules = self.read()
            if rules["apps"].get(app) == "block":
                raise ValueError("App blocked in Computer Use settings.")
            if all_sessions:
                self._set_mac_all(rules, True)
            elif not rules.get("mac_all") and session not in rules.setdefault("mac_sessions", []):
                rules["mac_sessions"].append(session)
                rules.setdefault("mac_session_ids", {})[session] = uuid4().hex
            self._write(rules)
            return self.mac_grant(session)

    def configure_mac(self, setting, enabled):
        with self.lock:
            rules = self.read()
            if setting == "clear_sessions" and enabled is True:
                rules.pop("mac_sessions", None)
                rules.pop("mac_session_ids", None)
            elif setting in {"mac_voice_locked", "mac_background"} and isinstance(enabled, bool):
                if rules.get(setting, False) != enabled:
                    rules[setting] = enabled
                    rules[setting + "_version"] = rules.get(setting + "_version", 0) + 1
            elif setting == "mac_all" and isinstance(enabled, bool):
                self._set_mac_all(rules, enabled)
            elif setting == "mac_preview" and isinstance(enabled, bool):
                rules[setting] = enabled
            else:
                raise ValueError()
            self._write(rules)

    def gmail_allowed(self, session, account):
        grant = self.read().get("gmail_read", {}).get(account)
        return grant == "all" or (isinstance(grant, list) and session in grant)

    def approve_gmail(self, session, account, *, all_sessions):
        with self.lock:
            rules = self.read()
            grants = rules.setdefault("gmail_read", {})
            if all_sessions:
                grants[account] = "all"
            elif grants.get(account) != "all" and session not in grants.setdefault(account, []):
                grants[account].append(session)
            self._write(rules)

    def revoke_gmail(self, account):
        with self.lock:
            rules = self.read()
            rules.get("gmail_read", {}).pop(account, None)
            self._write(rules)

    def forget_session(self, session):
        with self.lock:
            rules = self.read()
            changed = False
            if session in rules.get("mac_sessions", []):
                rules["mac_sessions"].remove(session)
                rules.get("mac_session_ids", {}).pop(session, None)
                changed = True
            grants = rules.get("gmail_read", {})
            for account, sessions in list(grants.items()):
                if isinstance(sessions, list) and session in sessions:
                    sessions.remove(session)
                    if not sessions:
                        del grants[account]
                    changed = True
            if changed:
                self._write(rules)

    def website_decision(self, site):
        rules = self.read()
        return rules["sites"].get(site, rules["browser_default"])

    def set_browser_default(self, decision):
        if decision not in BROWSER_DEFAULTS:
            raise ValueError("Choose Ask, Always allow or Block.")
        with self.lock:
            rules = self.read()
            rules["browser_default"] = decision
            self._write(rules)

    def _write(self, rules):
        with NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False) as temp:
            json.dump(rules, temp)
        Path(temp.name).replace(self.path)

    def personal_source(self, source, provider):
        # Never transfer a grant to a different backend.
        with self.lock:
            rules = self.read()
            rules.setdefault("sources", {})[source] = provider
            for op in ("read", "update"):
                key = f"{op}:{source}"
                if key in PERSONAL:
                    rules["personal"][key] = "block"
                    rules.get("personal_grants", {}).pop(key, None)
                    rules.setdefault("personal_revisions", {})[key] = uuid4().hex
            self._write(rules)

    def remember_personal(self, key, provider, recipient, revision):
        """Commit the reviewed read only after a successful, still-current request."""
        with self.lock:
            state = self.read()
            if (
                not recipient
                or personal_mode(state, key, provider) != "auto"
                or state.get("personal_revisions", {}).get(key) != revision
            ):
                raise ValueError("Personal access changed. Ask again.")
            state.setdefault("personal_grants", {})[key] = [provider, recipient]
            state.setdefault("personal_revisions", {})[key] = uuid4().hex
            self._write(state)

    def set(self, group, target, decision, *, from_prompt=False):
        if group not in RULE_GROUPS or (
            decision not in BROWSER_DEFAULTS
            and not (group == "personal" and decision == "auto")
            and (group != "sites" or decision != "default")
        ):
            raise ValueError("Choose Allow, Block or Ask.")
        if group == "sites":
            target = website_origin(target)
        elif group == "personal":
            if (
                target not in PERSONAL
                or (decision in ("auto", "allow") and target not in AUTOMATIC_READS)
                or (decision == "allow" and target == "read:location")
            ):
                raise ValueError("Choose an available personal permission.")
        elif target not in SUPPORTED_APPS and (
            decision == "allow" or target not in discover_apps()
        ):
            raise ValueError("Choose a supported desktop app.")
        with self.lock:
            rules = self.read()
            fallback = rules["browser_default"] if group == "sites" else "ask"
            if from_prompt and rules[group].get(target, fallback) == "block":
                raise ValueError("Change the blocked permission in Settings first.")
            if group == "personal":
                source = target.split(":")[1]
                provider = rules.get("sources", {}).get(source)
                if (
                    decision in ("auto", "allow")
                    and provider
                    and provider != AUTOMATIC_READS[target]
                ):
                    raise ValueError("Choose an available personal permission.")
                rules.get("personal_grants", {}).pop(target, None)
                rules.setdefault("personal_revisions", {})[target] = uuid4().hex
            default = {"sites": "default", "personal": None, "apps": "ask"}
            if decision == default[group]:
                rules[group].pop(target, None)
            else:
                rules[group][target] = decision
            self._write(rules)
            return rules[group]
