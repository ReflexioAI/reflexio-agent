"""Service-owned task tabs in the host's paired Chrome profile."""

import json
import os
import queue
import re
import subprocess
import sys
import threading
from contextlib import closing, suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from keyring.errors import KeyringError
from playwright._impl._driver import compute_driver_executable

from reflexio_agent.configuration.permissions import PermissionRules, website_origin
from reflexio_agent.secrets import credential

MAC_CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def profile_options(profile):
    if not profile:
        return []
    options = ["--profile-dir-name", profile]
    # Explicitly launch the chosen Mac profile and verify the extension handshake.
    # Playwright otherwise requires a discoverable extension record on disk.
    if sys.platform == "darwin" and MAC_CHROME.is_file():
        options.extend(["--executable-path", str(MAC_CHROME)])
    return options


class ExtensionNotFound(ValueError):
    pass


class WebsiteApproval(ValueError):
    def __init__(self, site, *, inspect):
        super().__init__(f"Chrome needs approval to use {site}.")
        self.site = site
        self.inspect = inspect


def snapshot_origin(snapshot):
    urls = re.findall(r"(?m)^### Page\n- Page URL: ([^\r\n]+)", snapshot)
    if len(urls) != 1:
        raise ValueError("Chrome did not report the current website.")
    return "" if urls[0] == "about:blank" else website_origin(urls[0])


def main_page_snapshot(snapshot):
    # Playwright includes iframe accessibility trees inside the parent snapshot.
    # Only return the approved tab's tree, without iframe contents or popup metadata.
    _, _, tree = snapshot.partition("\n### Snapshot\n```yaml\n")
    tree = tree.partition("\n```")[0]
    lines = []
    frame_indent = None
    for line in tree.splitlines():
        content = line.lstrip(" ")
        indent = len(line) - len(content)
        if frame_indent is not None and (not content.strip() or indent > frame_indent):
            continue
        frame_indent = None
        if re.match(r"- iframe(?:\s|:|$)", content):
            frame_indent = indent
            continue
        lines.append(line)
    return "\n".join(lines)


def main_page_target(target, snapshot):
    if re.fullmatch(r"(?:f\d+)?e\d+", target):
        # Ignore accessible names and values when looking for actual Playwright refs.
        markup = re.sub(r'"(?:[^"\\]|\\.)*"', '""', snapshot)
        if f"[ref={target}]" not in markup:
            raise ValueError("Use a current element reference from the main Chrome page.")
        return target
    if ">>" in target:
        raise ValueError("Use a main-page selector or an element reference.")
    return "css=" + target.removeprefix("css=")


class Bridge:
    def __init__(self, token, profile="", *, background=True):
        self.directory = TemporaryDirectory(prefix="reflexio-chrome-")
        env = {
            k: os.environ[k]
            for k in (
                "HOME",
                "USERPROFILE",
                "LOCALAPPDATA",
                "SYSTEMROOT",
                "PATH",
                "DISPLAY",
                "XAUTHORITY",
                "WAYLAND_DISPLAY",
                "XDG_RUNTIME_DIR",
                "TMPDIR",
                "TEMP",
            )
            if k in os.environ
        }
        env["PLAYWRIGHT_MCP_EXTENSION_TOKEN"] = token
        self.token = token
        self.proc = subprocess.Popen(
            [
                *compute_driver_executable(),
                "mcp",
                "--extension",
                "--browser",
                "chrome",
                *profile_options(profile),
                *(["--background"] if background else []),
                "--no-webmcp",
                "--caps",
                "vision",
                "--timeout-navigation",
                "20000",
                "--output-dir",
                self.directory.name,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=self.directory.name,
            env=env,
            text=True,
            encoding="utf-8",
        )
        self.responses = queue.Queue()
        self.sequence = 0
        threading.Thread(target=self.read, daemon=True).start()
        try:
            self.request(
                "initialize",
                {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "Reflexio", "version": "1"},
                },
            )
            self.write({"method": "notifications/initialized"})
        except Exception:
            self.close()
            raise

    def read(self):
        try:
            assert self.proc.stdout
            for line in self.proc.stdout:
                self.responses.put(json.loads(line))
        finally:
            self.responses.put(None)

    def write(self, payload):
        assert self.proc.stdin
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", **payload}) + "\n")
        self.proc.stdin.flush()

    def request(self, method, params):
        self.sequence += 1
        self.write({"id": self.sequence, "method": method, "params": params})
        while True:
            reply = self.responses.get(timeout=35)
            if reply is None or "error" in reply:
                raise OSError("Chrome bridge disconnected.")
            if reply.get("id") == self.sequence:
                return reply["result"]

    def tool(self, name, **args):
        result = self.request("tools/call", {"name": name, "arguments": args})
        if result.get("isError"):
            detail = " ".join(item.get("text", "") for item in result["content"])
            if "Playwright Extension not found" in detail:
                raise ExtensionNotFound(
                    "Playwright could not find the extension in the Chrome profile. "
                    "Open chrome://version in Chrome. Enter the last folder of Profile Path "
                    "in Settings → Browser → Chrome profile."
                )
            if "did not connect within" in detail:
                raise ValueError(
                    "Chrome opened the connection page but the extension did not "
                    "respond. Check that the token and Chrome profile match."
                )
            if "executable" in detail.lower() and "not found" in detail.lower():
                raise ValueError("Playwright could not locate Google Chrome on the service host.")
            if "net::ERR_" in detail:
                code = re.search(r"net::ERR_[A-Z_]+", detail)
                if code:
                    raise ValueError("Chrome could not load the page (" + code[0] + ").")
            if "TimeoutError:" in detail and name in {"browser_click", "browser_type"}:
                raise ValueError(
                    "Chrome timed out interacting with the element. Keep the Reflexio task tab "
                    "selected and inspect the page before retrying."
                )
            raise ValueError(
                "Chrome action failed. Check the extension and inspect the page before retrying."
            )
        return "\n".join(
            item["text"] for item in result["content"] if item["type"] == "text"
        ).replace(self.token, "[redacted]")[:6000]

    def close(self):
        if self.proc.stdin:
            with suppress(BrokenPipeError):
                self.proc.stdin.close()
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        if self.proc.stdout:
            self.proc.stdout.close()
        self.directory.cleanup()


def open_bridge(token, profile, *, background=True):
    bridge = Bridge(token, profile, background=background)
    if profile or sys.platform != "darwin" or not MAC_CHROME.is_file():
        return bridge
    # Prefer the installed extension's discovered profile, including secondary profiles.
    # Only retry discovery, before issuing any requested browser action.
    try:
        bridge.tool("browser_snapshot")
    except ExtensionNotFound:
        bridge.close()
        return Bridge(token, "Default", background=background)
    except Exception:
        bridge.close()
        raise
    return bridge


class Chrome:
    def __init__(self, root):
        self.enabled = root / "chrome-paired"
        self.rules = PermissionRules(root)
        self.tabs = {}
        self.lock = threading.RLock()

    def configure(self, action, token="", profile=None):
        with self.lock:
            if action in {"connect", "test"}:
                saved_profile = self.enabled.read_text() if self.enabled.exists() else ""
                if profile is None:
                    profile = saved_profile
                if not isinstance(profile, str) or not re.fullmatch(
                    r"(?:Default|Profile [0-9]+)?", profile
                ):
                    raise ValueError("Enter the Chrome profile folder name, such as Profile 1.")
                if action == "test":
                    if not self.enabled.exists():
                        raise ValueError("Connect Chrome first.")
                    token = credential("get", "playwright-extension")
                elif token == "" and self.enabled.exists():
                    # A blank token while paired keeps the saved token, so the
                    # profile can change without pasting the token again.
                    token = credential("get", "playwright-extension")
                if not isinstance(token, str):
                    raise ValueError("Enter a Chrome extension token.")
                token = token.strip().removeprefix("PLAYWRIGHT_MCP_EXTENSION_TOKEN=")
                if not re.fullmatch(r"[A-Za-z0-9_+/=-]{20,256}", token):
                    raise ValueError("Paste the token from the Playwright extension.")
                try:
                    with closing(open_bridge(token, profile)) as bridge:
                        bridge.tool("browser_snapshot")
                except (OSError, queue.Empty):
                    raise ValueError(
                        "The Playwright bridge did not respond. Restart the service "
                        "and test the Chrome connection again."
                    ) from None
                if action == "connect":
                    credential("set", "playwright-extension", token)
                if action == "connect" or profile != saved_profile:
                    self.enabled.write_text(profile)
                    self.close()
            elif action == "disconnect" and self.enabled.exists():
                credential("delete", "playwright-extension")
                self.enabled.unlink()
                self.close()
            elif action not in {"status", "disconnect"}:
                raise ValueError("Unknown Chrome setting.")
            return self.enabled.exists()

    def token_hint(self):
        """Return the saved token's last four characters, enough to recognize it."""
        if not self.enabled.exists():
            return ""
        try:
            token = credential("get", "playwright-extension")
        except (RuntimeError, KeyringError, OSError):
            return ""
        return token[-4:] if len(token) >= 20 else ""

    def close(self):
        with self.lock:
            for tab in self.tabs.values():
                tab.close()
            self.tabs.clear()

    def act(self, session, args, *, granted=None, prompt=None, check=None):
        if granted is None:
            granted = set()
        while True:
            try:
                return self._act(session, args, granted, check)
            except WebsiteApproval as request:
                if prompt is None:
                    raise
                prompt("chrome", request.site, None)
                granted.add(request.site)
                if request.inspect:
                    # A link or redirect may already have navigated. Never repeat a click or
                    # type into a different page with references from the previous snapshot.
                    args = {"op": "inspect"}

    def authorize(self, site, granted, *, inspect=False):
        if not site:
            return
        decision = self.rules.read()["sites"].get(site)
        if decision == "block":
            raise ValueError(f"Chrome website blocked in Settings: {site}")
        if decision != "allow" and site not in granted:
            raise WebsiteApproval(site, inspect=inspect)

    def _act(self, session, args, granted, check):
        with self.lock:
            if not self.enabled.exists():
                raise ValueError("Chrome has been disconnected.")
            op = args["op"]
            if op == "open":
                self.authorize(website_origin(args["url"]), granted)
            if session not in self.tabs:
                if op not in {"inspect", "open"}:
                    raise ValueError("This chat has a fresh Chrome tab. Open or inspect it first.")
                token = credential("get", "playwright-extension")
                if not token:
                    raise ValueError("Reconnect Chrome in Settings.")
                if len(self.tabs) >= 8:
                    oldest = next(iter(self.tabs))
                    self.tabs.pop(oldest).close()
                # Chrome can suspend rendering in inactive tabs. Playwright's
                # click stability checks need animation frames from this tab.
                self.tabs[session] = open_bridge(token, self.enabled.read_text(), background=False)
            tab = self.tabs.pop(session)
            self.tabs[session] = tab
            try:
                target = args.get("ref") or args["selector"] if op in {"click", "fill"} else None
                if op in {"click", "fill", "scroll"}:
                    snapshot = tab.tool("browser_snapshot")
                    site = snapshot_origin(snapshot)
                    self.authorize(site, granted, inspect=True)
                    if target is not None:
                        target = main_page_target(target, main_page_snapshot(snapshot))
                    if not site:
                        raise ValueError("Open an approved website in the Chrome task tab first.")
                if check:
                    check()
                if op == "open":
                    tab.tool("browser_navigate", url=args["url"])
                elif op == "click":
                    tab.tool("browser_click", target=target)
                elif op == "fill":
                    tab.tool("browser_type", target=target, text=args["value"])
                elif op == "scroll":
                    tab.tool("browser_mouse_wheel", deltaY=int(args["pixels"]))
                elif op != "inspect":
                    raise ValueError("Use open, inspect, click, fill or scroll in paired Chrome.")
                snapshot = tab.tool("browser_snapshot")
                site = snapshot_origin(snapshot)
                self.authorize(site, granted, inspect=True)
                return f"### Page\n- Page URL: {site or 'about:blank'}\n" + main_page_snapshot(
                    snapshot
                ), None
            except (queue.Empty, OSError):
                self.tabs.pop(session).close()
                raise ValueError(
                    "Chrome disconnected. Inspect the page before repeating an action."
                ) from None
