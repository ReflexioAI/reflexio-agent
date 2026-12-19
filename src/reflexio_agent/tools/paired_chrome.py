"""Service-owned task tabs in the host's paired Chrome profile."""

import base64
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
from reflexio_agent.configuration.storage import internal
from reflexio_agent.secrets import credential
from reflexio_agent.tools import voice_mail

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


class ReviewPage(Exception):
    """Drop the Chrome lock before waiting for an action decision."""


class WebsiteApproval(ValueError):
    def __init__(self, site, *, inspect):
        super().__init__(f"Chrome needs approval to use {site}.")
        self.site = site
        self.inspect = inspect


# Keep this adapter fixed. The model supplies JSON data, never Playwright code.
DOCUMENT_OPERATION = """async (page, input) => {
  const key = Symbol.for("reflexio.chrome.document");
  if (!page[key]) {
    page[key] = crypto.randomUUID();
    page.on("framenavigated", frame => {
      if (frame === page.mainFrame()) page[key] = crypto.randomUUID();
    });
  }
  const state = () => ({url: page.url(), document: page[key]});
  const matches = () => input.url === page.url() && input.document === page[key];
  const moved = () => ({...state(), moved: true});
  if (input.op === "location") return state();
  if (input.op === "open") {
    await page.goto(input.target, {waitUntil: "domcontentloaded", timeout: 20000});
    return state();
  }
  if (!matches()) return moved();
  if (input.op === "preview") {
    // An approved top-level document does not grant access to child frames.
    if (page.frames().length !== 1) return {};
    let changed = false;
    const attached = () => { changed = true; };
    page.on("frameattached", attached);
    try {
      const image = await page.screenshot({type:"jpeg", quality:65, scale:"css",
        timeout:1500, mask:[page.locator('input[type=password],iframe,frame')]});
      if (changed || !matches() || image.length > 350000) return {};
      return {image: image.toString("base64")};
    } catch { return {}; }
    finally { page.off("frameattached", attached); }
  }
  if (input.op === "inspect") {
    const tree = await page.ariaSnapshot({mode: "ai"});
    return matches() ? {...state(), tree: tree.slice(0, 6000)} : moved();
  }
  const element = await page.locator(input.target).elementHandle({timeout: 5000});
  try {
    if (!matches()) return moved();
    if (input.op === "click") await element.click({timeout: 5000});
    if (input.op === "fill") await element.fill(input.value, {timeout: 5000});
    if (input.op === "scroll") {
      await element.evaluate((root, pixels) => root.scrollBy(0, pixels), input.value);
    }
    return state();
  } finally {
    await element.dispose().catch(() => {});
  }
}"""


def main_page_snapshot(tree):
    # Playwright includes iframe accessibility trees inside the parent snapshot.
    # The parent page's approval does not authorize embedded websites.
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
        return "aria-ref=" + target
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

    def tool(self, name, *, truncate=True, **args):
        result = self.request("tools/call", {"name": name, "arguments": args})
        if result.get("isError"):
            detail = " ".join(item.get("text", "") for item in result["content"])
            if "Playwright Extension not found" in detail:
                searched = re.search(r'not found in "([^"]+)"', detail)
                if searched and not Path(searched[1]).parent.is_dir():
                    # Chrome creates its profile folder on first launch.
                    raise ExtensionNotFound(
                        "Google Chrome is not set up on the service host. Install Chrome "
                        "there, open it once, add the Playwright extension, then connect again."
                    )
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
            if "TimeoutError:" in detail and name in {"browser_click", "browser_run_code_unsafe"}:
                raise ValueError(
                    "Chrome timed out interacting with the element. Keep the Reflexio task tab "
                    "selected and inspect the page before retrying."
                )
            raise ValueError(
                "Chrome action failed. Check the extension and inspect the page before retrying."
            )
        output = "\n".join(
            item["text"] for item in result["content"] if item["type"] == "text"
        ).replace(self.token, "[redacted]")
        return output[:6000] if truncate else output

    def document(self, op, **args):
        data = json.dumps({**args, "op": op})
        operation = voice_mail.OPERATION if op == "voice_mail" else DOCUMENT_OPERATION
        report = self.tool(
            "browser_run_code_unsafe",
            truncate=False,
            code=f"async page => ({operation})(page, {data})",
            _meta={"json": True},
        )
        value = json.loads(json.loads(report)["result"])
        if value.get("moved"):
            raise ValueError("The Chrome page changed. Inspect the new page before retrying.")
        return value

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
        self.enabled = internal(root, "chrome-paired")
        self.rules = PermissionRules(root)
        self.tabs = {}
        self.conversation_sites: dict[str, set[str]] = {}
        self.lock = threading.RLock()
        self.approvals_lock = threading.Lock()
        self.pairing = 0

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
            with self.approvals_lock:
                self.pairing += 1
                self.conversation_sites.clear()
            for tab in self.tabs.values():
                tab.close()
            self.tabs.clear()

    def approve_website(self, session, site, pairing, scope):
        with self.approvals_lock:
            self.check_website_request(site, pairing)
            if scope == "conversation":
                self.conversation_sites.setdefault(session, set()).add(site)
            elif scope == "always":
                self.rules.set("sites", site, "allow", from_prompt=True)

    def voice_context(self, session, nonce):
        """Only verified dictation from this live task tab, never its inbox or signature."""
        with self.lock:
            owner, fields = getattr(self.tabs.get(session), "voice_draft", (None, {}))
            return fields if nonce == owner else {}

    def check_pairing(self, pairing):
        if pairing != self.pairing:
            raise ValueError("Chrome pairing changed. Ask Reflexio to open the site again.")

    def check_website_request(self, site, pairing):
        self.check_pairing(pairing)
        if self.rules.website_decision(site) == "block":
            raise ValueError(f"Chrome website blocked in Settings: {site}")

    def act(
        self,
        session,
        args,
        *,
        granted=None,
        prompt=None,
        check=None,
        pairing=None,
        show_frame=None,
        voice="",
        review=None,
    ):
        if pairing is None:
            pairing = self.pairing
        if granted is None:
            granted = set()
        expected = None
        while True:
            try:
                return self._act(
                    session, args, granted, check, pairing, show_frame, voice, review, expected
                )
            except ReviewPage as pending:
                expected, site = pending.args
                assert review is not None
                review(site)
            except WebsiteApproval as request:
                if prompt is None:
                    raise
                prompt("chrome", request.site, None, pairing=pairing)
                granted.add(request.site)
                if request.inspect:
                    # A link or redirect may already have navigated. Never repeat a click or
                    # type into a different page with references from the previous snapshot.
                    args = {"op": "inspect"}

    def authorize(self, session, site, granted, *, inspect=False):
        decision = self.rules.website_decision(site)
        if decision == "block":
            raise ValueError(f"Chrome website blocked in Settings: {site}")
        if decision != "allow" and site not in granted:
            with self.approvals_lock:
                if site not in self.conversation_sites.get(session, ()):
                    raise WebsiteApproval(site, inspect=inspect)

    def _act(
        self,
        session,
        args,
        granted,
        check,
        pairing,
        show_frame,
        voice="",
        review=None,
        expected=None,
    ):
        with self.lock:
            if not self.enabled.exists():
                raise ValueError("Chrome has been disconnected.")
            self.check_pairing(pairing)
            op = args["op"]
            if op == "open":
                self.authorize(session, website_origin(args["url"]), granted)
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
                if check:
                    check()
                # Reopening the same live editor must not navigate away from it.
                owner = getattr(tab, "voice_draft", (None,))[0]
                if op == "open" and not (voice and owner == voice):
                    self.authorize(session, website_origin(args["url"]), granted)
                    state = tab.document("open", target=args["url"])
                else:
                    state = tab.document("location")
                if voice:
                    if not state["url"].startswith(voice_mail.URL):
                        raise ValueError("Open Gmail in Chrome and check the signed-in account.")
                    self.authorize(session, website_origin(state["url"]), granted)
                    if check:
                        check()
                    tab.voice_draft = (None, {})
                    result = tab.document("voice_mail", voice=voice, edit=args["edit"])
                    if "dictation" in result:
                        tab.voice_draft = (voice, result["dictation"])
                    return result["reply"], None
                tree = self._observe(session, tab, state, granted)
                if op in {"click", "fill", "scroll"}:
                    if state["url"] == "about:blank":
                        raise ValueError("Open an approved website in the Chrome task tab first.")
                    target = (
                        "html"
                        if op == "scroll"
                        else main_page_target(args.get("ref") or args["selector"], tree)
                    )
                    if review:
                        identity = (state["url"], state.get("document"), tree)
                        if expected is None:
                            raise ReviewPage(identity, website_origin(state["url"]))
                        if expected != identity:
                            raise ValueError("Page changed during review. Inspect the page again.")
                    value = int(args["pixels"]) if op == "scroll" else args.get("value")
                    if check:
                        check()
                    self.authorize(session, website_origin(state["url"]), granted, inspect=True)
                    state = tab.document(op, **state, target=target, value=value)
                    tree = self._observe(session, tab, state, granted)
                elif op not in {"inspect", "open"}:
                    raise ValueError("Use open, inspect, click, fill or scroll in paired Chrome.")
                if show_frame and state["url"] != "about:blank":
                    frame = b""
                    with suppress(ValueError, OSError, queue.Empty, KeyError):
                        data = tab.document("preview", **state)
                        frame = base64.b64decode(data["image"], validate=True)
                    show_frame("Chrome", op, frame)
                return f"### Page\n- Page URL: {state['url']}\n{tree}", None
            except (queue.Empty, OSError):
                self.tabs.pop(session).close()
                raise ValueError(
                    "Chrome disconnected. Inspect the page before repeating an action."
                ) from None

    def _observe(self, session, tab, state, granted):
        url = state["url"]
        if url == "about:blank":
            return ""
        self.authorize(session, website_origin(url), granted, inspect=True)
        result = tab.document("inspect", **state)
        return main_page_snapshot(result["tree"])
