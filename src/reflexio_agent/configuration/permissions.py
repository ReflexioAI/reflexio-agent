import json
import re
from ipaddress import ip_address
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from filelock import FileLock

SUPPORTED_APPS = ("Calculator", "Calendar", "Notes", "Reminders", "TextEdit")
RULE_GROUPS = {"sites", "apps"}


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


class PermissionRules:
    def __init__(self, root):
        self.path = root / "permissions.json"
        self.lock = FileLock(str(self.path) + ".lock")

    def read(self):
        try:
            return json.loads(self.path.read_text())
        except FileNotFoundError:
            return {"sites": {}, "apps": {}}

    def set(self, group, target, decision, *, from_prompt=False):
        if group not in RULE_GROUPS or decision not in {"allow", "block", "ask"}:
            raise ValueError("Choose Allow, Block or Ask.")
        if group == "sites":
            target = website_origin(target)
        elif target not in SUPPORTED_APPS:
            raise ValueError("Choose a supported desktop app.")
        with self.lock:
            rules = self.read()
            if from_prompt and rules[group].get(target) == "block":
                raise ValueError("Change the blocked permission in Settings first.")
            if decision == "ask":
                rules[group].pop(target, None)
            else:
                rules[group][target] = decision
            with NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False) as temp:
                json.dump(rules, temp)
            Path(temp.name).replace(self.path)
            return rules[group]
