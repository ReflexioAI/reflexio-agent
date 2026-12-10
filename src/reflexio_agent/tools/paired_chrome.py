"""Service-owned task tabs in the host's paired Chrome profile."""

import json
import os
import queue
import re
import subprocess
import threading
from contextlib import suppress
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright._impl._driver import compute_driver_executable

from reflexio_agent.secrets import credential


class Bridge:
    def __init__(self, token):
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
                "--background",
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


class Chrome:
    def __init__(self, root):
        self.enabled = root / "chrome-paired"
        self.tabs = {}
        self.lock = threading.RLock()

    def configure(self, action, token=""):
        with self.lock:
            if action == "connect":
                if not isinstance(token, str):
                    raise ValueError("Enter a Chrome extension token.")
                token = token.strip().removeprefix("PLAYWRIGHT_MCP_EXTENSION_TOKEN=")
                if not re.fullmatch(r"[A-Za-z0-9_+/=-]{20,256}", token):
                    raise ValueError("Paste the token from the Playwright extension.")
                credential("set", "playwright-extension", token)
                self.enabled.touch()
                self.close()
            elif action == "disconnect" and self.enabled.exists():
                credential("delete", "playwright-extension")
                self.enabled.unlink()
                self.close()
            elif action not in {"status", "disconnect"}:
                raise ValueError("Unknown Chrome setting.")
            return self.enabled.exists()

    def close(self):
        with self.lock:
            for tab in self.tabs.values():
                tab.close()
            self.tabs.clear()

    def act(self, session, args):
        with self.lock:
            if not self.enabled.exists():
                raise ValueError("Chrome has been disconnected.")
            op = args["op"]
            if op == "open":
                url = urlsplit(args["url"])
                if (
                    url.scheme not in {"http", "https"}
                    or not url.hostname
                    or url.username is not None
                ):
                    raise ValueError("Open an HTTP or HTTPS URL without credentials.")
            if session not in self.tabs:
                if op not in {"inspect", "open"}:
                    raise ValueError("This chat has a fresh Chrome tab. Open or inspect it first.")
                token = credential("get", "playwright-extension")
                if not token:
                    raise ValueError("Reconnect Chrome in Settings.")
                if len(self.tabs) >= 8:
                    oldest = next(iter(self.tabs))
                    self.tabs.pop(oldest).close()
                self.tabs[session] = Bridge(token)
            tab = self.tabs.pop(session)
            self.tabs[session] = tab
            try:
                if op == "open":
                    tab.tool("browser_navigate", url=args["url"])
                elif op == "click":
                    tab.tool("browser_click", target=args.get("ref") or args["selector"])
                elif op == "fill":
                    tab.tool(
                        "browser_type",
                        target=args.get("ref") or args["selector"],
                        text=args["value"],
                    )
                elif op == "scroll":
                    tab.tool("browser_mouse_wheel", deltaY=int(args["pixels"]))
                elif op != "inspect":
                    raise ValueError("Use open, inspect, click, fill or scroll in paired Chrome.")
                return tab.tool("browser_snapshot"), None
            except (queue.Empty, OSError):
                self.tabs.pop(session).close()
                raise ValueError(
                    "Chrome disconnected. Inspect the page before repeating an action."
                ) from None
