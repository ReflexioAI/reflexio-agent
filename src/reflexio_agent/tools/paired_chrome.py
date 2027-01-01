"""Service-owned task tabs in connected Chrome or dedicated per-chat browser contexts."""

import base64
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from contextlib import closing, suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from keyring.errors import KeyringError

from reflexio_agent.configuration.permissions import PermissionRules, website_origin
from reflexio_agent.configuration.storage import internal
from reflexio_agent.core.capabilities import ActionDenied
from reflexio_agent.secrets import credential
from reflexio_agent.tools import voice_mail, web_media
from reflexio_agent.tools.browser import UncertainAction, display_available, review_target
from reflexio_agent.tools.chromium import compute_driver_executable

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
  function identify(tab) {
    if (tab[key]) return;
    tab[key] = crypto.randomUUID();
    tab.on("framenavigated", frame => {
      if (frame === tab.mainFrame()) tab[key] = crypto.randomUUID();
    });
  }
  identify(page);
  // Only this bridge's initial blank and popups from its clicks are candidates.
  // Store exact Page handles in the driver. Never search by URL or tab position.
  const task = Symbol.for("reflexio.chrome.task");
  if (input.temporary && !page.context()[task] && page.url() === "about:blank")
    page.context()[task] = new Map([[page, {document: page[key]}]]);
  const tabs = input.temporary || input.op === "finish" ? page.context()[task] : null;
  const owned = tabs?.get(page);
  // Chrome can announce a popup after click() has resolved. Follow the click
  // through the bridge's settle period, stopping at the next operation.
  if (owned?.popup) {
    page.off("popup", owned.popup);
    owned.popup = null;
  }
  // Install before navigation. An editor may be usable long before load.
  function monitor(site) {
    if (window !== top || location.origin !== site) return;
    const key = Symbol.for("reflexio.chrome.untouched");
    if (window[key]) return;
    let edited = false, pointers = 0;
    const checkFrame = () => {
      if (document.activeElement?.matches("iframe,frame")) edited = true;
    };
    // Store no keys, text, coordinates or frame contents.
    for (const name of ["keydown", "input"])
      addEventListener(name, () => { edited = true; }, true);
    addEventListener("pointerdown", () => pointers++, true);
    addEventListener("blur", checkFrame);
    Object.defineProperty(window, key, {value: clicks => {
      checkFrame();
      return !edited && pointers === clicks;
    }});
  }
  async function untouched(tab, record) {
    if (tab.isClosed() || record.document !== tab[key]) return false;
    if (!record.site) return tab.url() === "about:blank";
    if (new URL(tab.url()).origin !== record.site) return false;
    const clean = await tab.evaluate(clicks =>
      window[Symbol.for("reflexio.chrome.untouched")]?.(clicks), record.clicks);
    return clean === true && record.document === tab[key];
  }
  if (input.op === "finish") {
    if (!tabs?.size) return {};
    // MCP creates a blank for this command if the last task tab was closed.
    if ([...tabs.keys()].every(tab => tab.isClosed()) &&
        page.context().pages().length === 1 && page.url() === "about:blank")
      await page.close({runBeforeUnload: true});
    // A popup is only attributable to the click if its opener also stayed
    // under agent control. Check children before closing their openers.
    for (const [tab, record] of [...tabs].reverse()) {
      const source = record.source;
      if (source && (!source.confirmed || !tabs.has(source.page) ||
          !await untouched(source.page, tabs.get(source.page)))) continue;
      if (await untouched(tab, record)) await tab.close({runBeforeUnload: true});
    }
    return {};
  }
  const state = () => ({url: page.url(), document: page[key]});
  const matches = () => input.url === page.url() && input.document === page[key];
  const moved = () => ({...state(), moved: true});
  if (input.op === "location") return state();
  if (input.op === "open") {
    if (owned && !await untouched(page, owned)) tabs.delete(page);
    if (tabs?.has(page)) {
      const site = new URL(input.target).origin;
      if (site !== owned.site) await page.context().addInitScript(monitor, site);
      owned.site = site;
    }
    const response = await page.goto(input.target, {waitUntil: "domcontentloaded", timeout: 20000});
    if (owned) {
      // A fragment jump returns no response and keeps the current monitor.
      if (response || owned.clicks === undefined) owned.clicks = 0;
      owned.document = page[key];
    }
    return state();
  }
  if (input.op === "release") {
    if (!matches()) return moved();
    await page.mouse.move(-1, -1);
    await page.mouse.up();
    return {};
  }
  if (!matches()) return moved();
  if (input.op === "manual") {
    // Only the paired human can supply normalized pointer events. This operation
    // is never dispatched from model arguments or returned as an observation.
    const { action, x, y } = input;
    const sensitive = 'iframe,frame,input[type=password],input[autocomplete=one-time-code]';
    const size = () => page.evaluate(() => [innerWidth, innerHeight]);
    const [width, height] = await size();
    if (action === "frame") {
      let changed = false;
      const attached = () => { changed = true; };
      page.on("frameattached", attached);
      try {
        const image = await page.screenshot({type:"jpeg", quality:68, scale:"css",
          timeout:3000, mask:[page.locator(sensitive)]});
        if (changed || !matches() || image.length > 750000) return moved();
        return {image: image.toString("base64"), width, height};
      } finally { page.off("frameattached", attached); }
    }
    if (!matches() || width !== input.width || height !== input.height) return moved();
    if (action === "scroll-up" || action === "scroll-down") {
      await page.evaluate(delta => window.scrollBy(0, delta), action === "scroll-up" ? -350 : 350);
    } else {
      const left = x * (width - 1), top = y * (height - 1);
      for (const element of await page.locator(sensitive).all()) {
        const box = await element.boundingBox({timeout:500});
        if (box && left >= box.x && top >= box.y &&
            left <= box.x + box.width && top <= box.y + box.height) return {blocked:true};
      }
      if (!matches()) return moved();
      await page.mouse.move(left, top);
      if (!matches()) return moved();
      if (action === "down") await page.mouse.down();
      if (action === "up") await page.mouse.up();
    }
    return matches() ? {} : moved();
  }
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
    if (!matches()) return moved();
    const scan = input.media ? await page.evaluate(MEDIA_SCAN, input.media) : {};
    return matches() ? {...state(), tree: tree.slice(0, 6000), scan} : moved();
  }
  const element = await page.locator(input.target).elementHandle({timeout: 5000});
  try {
    if (!matches()) return moved();
    if (input.op === "click") {
      if (owned && !await untouched(page, owned)) tabs.delete(page);
      if (!matches()) return moved();
      const source = {page, confirmed: false};
      const popup = child => {
        if (!tabs?.has(page) || !child.url() ||
            new URL(child.url()).origin !== new URL(input.url).origin) return;
        identify(child);
        tabs.set(child, {document: child[key], site: owned.site, clicks: 0, source});
      };
      if (owned) {
        owned.popup = popup;
        page.on("popup", popup);
      }
      try {
        await element.click({timeout: 5000});
        if (owned) {
          // A history change invalidates page references but retains the
          // document's pointer counter. The old element survives only there.
          const sameDocument = owned.document === page[key] ||
            await element.evaluate(() => true).catch(() => false);
          source.confirmed = sameDocument;
          owned.clicks = sameDocument ? owned.clicks + 1 : 0;
          owned.document = page[key];
        }
      } finally {
        if (owned) setTimeout(() => page.off("popup", popup), 250);
      }
    }
    if (input.op === "fill") await element.fill(input.value, {timeout: 5000});
    if (input.op === "scroll") {
      await element.evaluate((root, pixels) => root.scrollBy(0, pixels), input.value);
    }
    return state();
  } finally {
    await element.dispose().catch(() => {});
  }
}""".replace("MEDIA_SCAN", web_media.SCAN)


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
    temporary_for: str | None = None
    attached = False

    def __init__(self, token, profile="", *, background=True, engine="chrome"):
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
        if engine == "chrome":
            env["PLAYWRIGHT_MCP_EXTENSION_TOKEN"] = token
            connection = ["--extension", "--browser", "chrome", *profile_options(profile)]
        else:
            # One private, in-memory profile for this chat. Never attach to an
            # existing user profile or inherit Chrome's extension secret.
            if engine in {"firefox", "webkit"}:
                from reflexio_agent.tools.chromium import prepare_engine

                prepare_engine(engine)
            connection = ["--browser", engine, "--isolated"]
            if not display_available():
                connection.append("--headless")
            if "PLAYWRIGHT_BROWSERS_PATH" in os.environ:
                env["PLAYWRIGHT_BROWSERS_PATH"] = os.environ["PLAYWRIGHT_BROWSERS_PATH"]
        self.engine = engine
        self.token = token
        self.proc = subprocess.Popen(
            [
                *compute_driver_executable(),
                "mcp",
                *connection,
                *(["--background"] if background else []),
                "--no-webmcp",
                "--caps",
                "vision",
                # The MCP default adds a half-second pause to each video frame
                # and pointer event. Navigation and locator timeouts stay separate.
                "--timeout-settle",
                "75",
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
            if getattr(self, "engine", "chrome") != "chrome":
                if "TimeoutError:" in detail:
                    raise UncertainAction("Browser timed out. Inspect the result before retrying.")
                raise ValueError("Browser action failed. Check the task window and inspect again.")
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
                raise UncertainAction(
                    "Chrome timed out interacting with the element. Keep the Reflexio task tab "
                    "selected and inspect the page before retrying. The outcome is unknown. "
                    "A timeout alone does not confirm a human check."
                )
            raise ValueError(
                "Chrome action failed. Check the extension and inspect the page before retrying."
            )
        output = "\n".join(item["text"] for item in result["content"] if item["type"] == "text")
        if self.token:
            output = output.replace(self.token, "[redacted]")
        return output[:6000] if truncate else output

    def document(self, op, **args):
        data = json.dumps(
            {**args, "op": op, "temporary": bool(self.temporary_for) and op != "finish"}
        )
        operation = voice_mail.OPERATION if op == "voice_mail" else DOCUMENT_OPERATION
        report = self.tool(
            "browser_run_code_unsafe",
            truncate=False,
            code=f"async page => ({operation})(page, {data})",
            _meta={"json": True},
        )
        self.attached = True
        value = json.loads(json.loads(report)["result"])
        if value.get("moved"):
            raise ValueError("The browser page changed. Inspect the new page before retrying.")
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


class ConnectedPage:
    """An already-authorized document, never a lookup of the currently selected tab."""

    def __init__(self, browser, session, tab, state, granted, pairing):
        self.browser, self.session, self.tab = browser, session, tab
        self.state, self.granted, self.pairing = state, granted, pairing
        self.site = website_origin(state["url"])
        self.viewport = {}
        self.last_check = 0.0

    def check(self):
        self.browser.check_pairing(self.pairing)
        if self.browser.tabs.get(self.session) is not self.tab:
            raise ValueError("Browser tab closed. Inspect the page again.")

    def keep(self):
        self.tab.temporary_for = None

    def idle(self):
        # Recheck policy even when the phone has not opened the view yet.
        if time.monotonic() - self.last_check > 0.5:
            self.browser.authorize(self.session, self.site, self.granted)
            self.last_check = time.monotonic()

    def command(self, action, x, y, guard=None):
        with self.browser.lock:
            # Another chat may have held this lock during navigation. Recheck
            # the original device's grant before dispatching queued input.
            if guard:
                guard()
            self.check()
            self.browser.authorize(self.session, self.site, self.granted)
            try:
                data = self.tab.document(
                    "manual", **self.state, **self.viewport, action=action, x=x, y=y
                )
                self.browser.authorize(self.session, self.site, self.granted)
                if action == "frame":
                    self.viewport = {"width": data["width"], "height": data["height"]}
                    return base64.b64decode(data["image"], validate=True)
                if data.get("blocked"):
                    raise ValueError("Open embedded content directly on the host.")
                return {}
            except (OSError, queue.Empty, KeyError):
                raise ValueError("Browser control disconnected. Inspect the page again.") from None

    def resume(self):
        with self.browser.lock:
            self.check()
            try:
                tree = self.browser._observe(self.session, self.tab, self.state, self.granted)
            except (OSError, queue.Empty):
                raise ValueError("Browser disconnected. Inspect the page again.") from None
            return f"### Page\n- Page URL: {self.state['url']}\n{tree}"

    def release(self):
        with self.browser.lock:
            if self.browser.tabs.get(self.session) is self.tab:
                try:
                    self.tab.document("release", **self.state)
                except (OSError, queue.Empty, ValueError):
                    # No further actions in a tab whose mouse state is unknown.
                    self.browser.tabs.pop(self.session).close()

    def close(self):
        # Replacing a preview does not end the task.
        self.viewport.clear()


class Chrome:
    """Own the selected browser mode, website grants and per-conversation bridges."""

    def __init__(self, root):
        self.enabled = internal(root, "chrome-paired")
        self.preference = internal(root, "browser-mode")
        self.mode = self.preference.read_text() if self.preference.exists() else "auto"
        self.rules = PermissionRules(root)
        self.tabs = {}
        self.conversation_sites: dict[str, set[str]] = {}
        self.lock = threading.RLock()
        self.approvals_lock = threading.Lock()
        self.pairing = 0

    def select(self, mode):
        if mode not in {
            "auto",
            "chromium",
            "firefox",
            "webkit",
            "personal-firefox",
            "personal-webkit",
        }:
            raise ValueError("Unknown browser mode.")
        with self.lock:
            if mode != self.mode:
                self.preference.write_text(mode)
                self.mode = mode
                self.close()

    def selection(self):
        with self.lock:
            if self.mode == "auto":
                return "chromium", self.enabled.exists(), self.pairing
            return (
                self.mode.removeprefix("personal-"),
                self.mode.startswith("personal-"),
                self.pairing,
            )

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

    def finish_turn(self, session, turn):
        with self.lock:
            tab = self.tabs.get(session)
            if not turn or tab is None or tab.temporary_for != turn:
                return
            self.tabs.pop(session)
            # The extension can also attach to user tabs. Never ask it to
            # close an entire group, or retry against another active page.
            with closing(tab), suppress(OSError, queue.Empty, ValueError, KeyError):
                if tab.attached:
                    tab.document("finish")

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
            raise ValueError("Browser pairing changed. Ask Reflexio to open the site again.")

    def blocked(self, site):
        label = "Website" if self.mode.startswith("personal-") else "Chrome website"
        return ActionDenied(f"{label} blocked in Settings: {site}")

    def check_website_request(self, site, pairing):
        self.check_pairing(pairing)
        if self.rules.website_decision(site) == "block":
            raise self.blocked(site)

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
        offer=None,
        turn=None,
    ):
        if pairing is None:
            pairing = self.pairing
        if granted is None:
            granted = set()
        expected = None
        while True:
            try:
                return self._act(
                    session,
                    args,
                    granted,
                    check,
                    pairing,
                    show_frame,
                    voice,
                    review,
                    expected,
                    offer,
                    turn,
                )
            except ReviewPage as pending:
                expected, site = pending.args
                assert review is not None
                review(review_target(site, args, expected[2]))
            except WebsiteApproval as request:
                if prompt is None:
                    raise
                prompt("chrome", request.site, None, pairing=pairing)
                granted.add(request.site)
                if request.inspect:
                    # A link or redirect may already have navigated. Never repeat a click or
                    # type into a different page with references from the previous snapshot.
                    observation = {"op": "inspect"}
                    if kind := web_media.requested(args):
                        observation.update(media=kind, query=args.get("query", ""))
                    args = observation

    def authorize(self, session, site, granted, *, inspect=False):
        decision = self.rules.website_decision(site)
        if decision == "block":
            raise self.blocked(site)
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
        offer=None,
        turn=None,
    ):
        with self.lock:
            engine, connected, _ = self.selection()
            if not connected:
                raise ValueError("Chrome has been disconnected.")
            self.check_pairing(pairing)
            op = args["op"]
            if op == "open":
                self.authorize(session, website_origin(args["url"]), granted)
            if session not in self.tabs:
                if op not in {"inspect", "open"}:
                    raise ValueError("This chat has a fresh browser tab. Open or inspect it first.")
                if engine == "chromium":
                    token = credential("get", "playwright-extension")
                    if not token:
                        raise ValueError("Reconnect Chrome in Settings.")
                    bridge = open_bridge(token, self.enabled.read_text(), background=False)
                    bridge.temporary_for = turn
                else:
                    bridge = Bridge("", engine=engine, background=False)
                if len(self.tabs) >= 8:
                    oldest = next(iter(self.tabs))
                    self.tabs.pop(oldest).close()
                # Chrome can suspend rendering in inactive tabs. Playwright's
                # click stability checks need animation frames from this tab.
                self.tabs[session] = bridge
            tab = self.tabs.pop(session)
            self.tabs[session] = tab
            if voice or args.get("keep") is True:
                tab.temporary_for = None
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
                tree = self._observe(session, tab, state, granted, args)
                if offer and state["url"] != "about:blank":
                    offer(ConnectedPage(self, session, tab, state, granted, pairing))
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
                    if op == "fill":
                        # A draft may now depend on this editor, even on timeout.
                        tab.temporary_for = None
                    state = tab.document(op, **state, target=target, value=value)
                    tree = self._observe(session, tab, state, granted)
                    if offer:
                        offer(ConnectedPage(self, session, tab, state, granted, pairing))
                elif op not in {"inspect", "open"}:
                    raise ValueError(
                        "Use open, inspect, click, fill or scroll in a connected browser."
                    )
                if show_frame and state["url"] != "about:blank":
                    frame = b""
                    with suppress(ValueError, OSError, queue.Empty, KeyError):
                        data = tab.document("preview", **state)
                        frame = base64.b64decode(data["image"], validate=True)
                    show_frame(
                        {"chromium": "Chrome", "firefox": "Firefox", "webkit": "WebKit"}[engine],
                        op,
                        frame,
                    )
                if isinstance(tree, dict):
                    return tree, None
                return f"### Page\n- Page URL: {state['url']}\n{tree}", None
            except (queue.Empty, OSError):
                self.tabs.pop(session).close()
                raise ValueError(
                    "Browser disconnected. Inspect the page before repeating an action."
                ) from None

    def _observe(self, session, tab, state, granted, args=None):
        url = state["url"]
        if url == "about:blank":
            return ""
        try:
            self.authorize(session, website_origin(url), granted, inspect=True)
        except (WebsiteApproval, ActionDenied):
            # A redirect is visible before we have permission to monitor
            # interaction there. Never infer inactivity across that gap.
            tab.temporary_for = None
            raise
        if args and (kind := web_media.requested(args)):
            result = tab.document("inspect", **state, media=kind)
            self.authorize(session, website_origin(url), granted, inspect=True)
            return web_media.observation(main_page_snapshot(result["tree"]), result["scan"], args)
        result = tab.document("inspect", **state)
        return main_page_snapshot(result["tree"])
