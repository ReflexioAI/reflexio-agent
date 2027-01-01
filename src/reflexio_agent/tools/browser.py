import asyncio
import json
import os
import re
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import httpx

from reflexio_agent.configuration.permissions import website_origin
from reflexio_agent.core.capabilities import ActionDenied
from reflexio_agent.tools import web_media
from reflexio_agent.tools.chromium import (
    BROWSER_AVAILABLE,
    BROWSER_INSTALL,
    PlaywrightError,
    ensure_chromium,
    sync_playwright,
)


def origin(url):
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme in {"http", "https"} else ""


def review_target(site, args, snapshot):
    """Show the resolved main-page reference, with selectors and keys still opaque."""
    ref = args.get("ref")
    if args.get("op") in ("click", "fill") and isinstance(ref, str) and re.fullmatch(r"e\d+", ref):
        matches = [
            line.strip()
            for line in snapshot.splitlines()
            if re.fullmatch(
                rf'\s*- [\w-]+(?: "(?:[^"\\]|\\.)*")?(?: \[[^\]"]+\])* \[ref={ref}\]'
                r'(?: \[[^\]"]+\])*:?',
                line,
            )
        ]
        if len(matches) == 1 and len(matches[0]) <= 400:
            return {"site": site, "control": matches[0]}
    return site


FETCH_TIMEOUT = 8
MARKUP_TIMEOUT = 15


def display_available():
    """Whether the agent host can show a browser window for manual interaction."""
    return sys.platform in {"darwin", "win32"} or bool(os.getenv("DISPLAY"))


def failure(exc):
    """Describe a failed page action for the model, without Playwright's call log."""
    reason = " ".join(str(exc).split("Call log:")[0].split())[:300].rstrip(". ")
    return f"Browser action failed: {reason}. Inspect the page before retrying."


async def fetch_resource(method, url, headers, content, *, timeout: float = FETCH_TIMEOUT):
    async with (
        asyncio.timeout(timeout),
        httpx.AsyncClient(trust_env=False, timeout=timeout) as client,
    ):
        async with client.stream(method, url, headers=headers, content=content) as response:
            if (
                300 <= response.status_code < 400
                and "location" in response.headers
                or response.headers.get("content-encoding", "identity") != "identity"
            ):
                raise ValueError("Unsupported redirect or encoding")
            body = bytearray()
            async for chunk in response.aiter_raw():
                if len(body) + len(chunk) > 4 * 1024 * 1024:
                    raise ValueError("Resource exceeds limit")
                body.extend(chunk)
            forwarded = {
                k: v
                for k, v in response.headers.items()
                if k not in {"transfer-encoding", "connection", "content-length"}
            }
            return response.status_code, forwarded, bytes(body)


def launch_browser(chromium, *, visible=False):
    options = {"env": {}}
    if visible:
        options = {
            "headless": False,
            "env": {
                k: os.environ[k]
                for k in ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR")
                if k in os.environ
            },
        }
    try:
        return chromium.launch(**options)
    except PlaywrightError as exc:
        if "Executable doesn't exist" not in str(exc):
            raise
    if chromium.name in ("firefox", "webkit"):
        from reflexio_agent.tools.chromium import install_engine

        executable = install_engine(chromium.name, chromium.executable_path)
    else:
        executable = ensure_chromium(chromium.executable_path)
    return chromium.launch(executable_path=executable, **options)


class UncertainAction(ValueError):
    """An interaction may already have reached the page."""


class ManagedPage:
    """Bind an offer to one document, including reloads at the same URL."""

    def __init__(self, page, site, guard=None):
        self.guard = guard
        self.page = page
        self.site = site
        self.url = page.url
        self.changed = False
        self.position = None
        page.on("framenavigated", self.navigated)

    def navigated(self, frame):
        if frame == self.page.main_frame:
            self.changed = True

    def check(self):
        if self.guard:
            self.guard(self.site)
        if origin(self.page.url) != self.site:
            raise ValueError("Browser site changed. Request a new handoff.")
        if self.changed or self.page.url != self.url or self.page.is_closed() is True:
            raise ValueError("Browser page changed. Inspect it again before continuing.")

    def idle(self):
        self.page.wait_for_timeout(20)

    def release(self):
        # A lost pointer is a cancellation. Avoid clicking the original control.
        if self.page.is_closed() is not True:
            self.page.mouse.move(-1, -1)
            self.page.mouse.up()

    def command(self, action, x, y, guard=None):
        self.check()
        if action == "frame":
            return self.page.screenshot(type="jpeg", quality=70, scale="css", timeout=4000)
        if action.startswith("scroll-"):
            self.page.mouse.wheel(0, 350 if action == "scroll-down" else -350)
        else:
            size = self.page.viewport_size
            if action != "up" or self.position != (x, y):
                self.page.mouse.move(x * (size["width"] - 1), y * (size["height"] - 1))
                self.position = (x, y)
            if guard:
                guard()
            self.check()
            if action == "down":
                self.page.mouse.down()
            elif action == "up":
                self.page.mouse.up()
        return {}

    def close(self):
        self.page.remove_listener("framenavigated", self.navigated)


class Browser:
    def __init__(self, origins, *, prompt=None, state_file=None, remote=False, engine="chromium"):
        self.transport = ThreadPoolExecutor(max_workers=1)
        self.origins = set(origins)
        self.allowed = set(origins)
        self.paired: Callable | None = None
        self.before_action: Callable | None = None
        self.remote = remote
        self.prompt = prompt
        if engine not in {"chromium", "webkit", "firefox"}:
            raise ValueError("Unknown browser engine.")
        self.engine = engine
        self.state_file = (
            state_file.with_name(f"browser-{engine}-state.json")
            if state_file and engine != "chromium"
            else state_file
        )
        self.target = None
        self.uncertain = False
        self.markup_only = False
        self.last_click = None
        self.visible = bool(prompt and display_available())
        self.background = False
        self.started = False
        self.check_site: Callable | None = None
        self.driver = None
        self.page = None

    def act(self, args, *, review=None):
        if not BROWSER_AVAILABLE:
            raise ValueError(BROWSER_INSTALL)
        op = args["op"]
        self.started = True
        if self.background and self.before_action:
            self.before_action()
        if self.uncertain and op not in {"inspect", "verify", "handoff"}:
            raise ValueError(
                "Previous action outcome unknown. Inspect its effect before acting again."
            )
        if op == "open":
            self.offer(None)
        if self.paired and op == "handoff":
            if not self.prompt or not self.visible or not self.target:
                raise ValueError(
                    "Inspect the tab first. Host interaction requires a graphical display."
                )
            self.target.check()
            self.uncertain = True
            self.target.keep()
            self.prompt("handoff", self.target.site, None)
            self.target.check()
            return self.act({"op": "inspect"})
        if op == "verify":
            target = self.target
            if not self.remote or not self.prompt or target is None:
                raise ValueError(
                    "Verification needs a paired chat and an approved site. Inspect it first."
                )
            self.uncertain = True
            target.check()
            if self.paired:
                target.keep()
            self.prompt("verify", target.site, None, page=target)
            target.check()
            if self.paired:
                text, image = target.resume(), None
                self.uncertain = False
                self.last_click = None
            else:
                text, image = self.act({"op": "inspect"})
            return (
                "Control returned. Check the current page and intended effect before continuing. "
                "Do not repeat a completed action.\n" + text,
                image,
            )
        try:
            if self.paired:
                options = {"review": review} if review else {}
                if self.remote or self.visible:
                    options["offer"] = self.offer
                result = self.paired(args, **options)
            else:
                result = self.managed(args, review)
        except (PlaywrightError, TimeoutError, UncertainAction):
            # A blocked navigation may leave no document to inspect. Only
            # latch actions on an existing page whose effect could be repeated.
            if op in {"click", "fill", "scroll", "press"}:
                self.uncertain = True
            raise
        self.uncertain = False
        if op == "click":
            current = (args.get("ref"), args.get("selector"), result[0])
            if self.last_click == current:
                self.uncertain = True
                hint = (
                    "Offer browser(op=verify) for a human step."
                    if self.remote
                    else "Pause and explain the obstruction."
                )
                return (
                    "Repeated click returned the same page text. Check the intended effect. "
                    "This does not confirm a verification request. " + hint + "\n" + result[0],
                    result[1],
                )
            self.last_click = current
        elif op != "inspect":
            self.last_click = None
        return result

    def offer(self, target):
        if self.target:
            self.target.close()
        self.target = target

    def guard_site(self, site):
        if (
            self.check_site
            and site
            and site != "about:blank"
            and self.check_site(website_origin(site)) == "block"
        ):
            raise ActionDenied("Website access blocked.")

    def managed(self, args, review):
        op = args["op"]
        if op == "press" and (
            not self.background
            or not isinstance(args.get("ref"), str)
            or not args["ref"]
            or args.get("key") not in ("Enter", "Tab", "Escape", "ArrowUp", "ArrowDown")
        ):
            raise ValueError(
                "Use a control reference and a supported key in the background browser."
            )

        guard_site = self.guard_site

        if op == "open":
            site = origin(args["url"])
            if not site or not urlsplit(site).hostname or urlsplit(site).username is not None:
                raise ValueError("Open an HTTP or HTTPS URL without credentials.")
            guard_site(site)
            if site not in self.allowed:
                if not self.prompt:
                    raise ValueError("Origin is outside configured browser scope")
                self.prompt("allow", site, None)
                self.allowed.add(site)
        if not self.allowed and not self.prompt:
            raise ValueError("Set browser_origins in config.yaml first")
        if self.page is None:
            if op != "open":
                raise ValueError(
                    "No page is open. First use "
                    '{"tool":"browser","args":{"op":"open","url":"..."}} with the requested URL.'
                )
            from reflexio_agent.tools.mac_control import desktop_locked

            if self.visible and desktop_locked():
                self.visible = False
            self.driver = sync_playwright().start()
            try:
                browser = launch_browser(getattr(self.driver, self.engine), visible=self.visible)
                state = (
                    json.loads(self.state_file.read_text())
                    if self.state_file and self.state_file.exists()
                    else None
                )
                ctx = browser.new_context(
                    service_workers="block", accept_downloads=False, storage_state=state
                )

                def route(request):
                    if self.markup_only and (
                        request.request.resource_type != "document"
                        or request.request.frame != page.main_frame
                    ):
                        return request.abort()
                    destination = origin(request.request.url)
                    if destination not in self.allowed:
                        return request.abort()
                    try:
                        guard_site(destination)
                        if self.background and self.before_action:
                            self.before_action()
                    except (ValueError, InterruptedError):
                        return request.abort()
                    req = request.request
                    headers = req.all_headers()
                    headers["accept-encoding"] = "identity"
                    try:
                        options = {"timeout": MARKUP_TIMEOUT} if self.markup_only else {}
                        future = self.transport.submit(
                            asyncio.run,
                            fetch_resource(
                                req.method, req.url, headers, req.post_data_buffer, **options
                            ),
                        )
                        status, forwarded, body = future.result(
                            timeout=options.get("timeout", FETCH_TIMEOUT) + 1
                        )
                        if self.markup_only:
                            # Also block media deferred until after DOMContentLoaded.
                            csp = "content-security-policy"
                            previous = forwarded.get(csp, "")
                            forwarded[csp] = (previous + ", " if previous else "") + (
                                "default-src 'none'; form-action 'none'"
                            )
                            forwarded.pop("link", None)
                        return request.fulfill(status=status, headers=forwarded, body=body)
                    except (httpx.HTTPError, TimeoutError, ValueError):
                        return request.abort()

                ctx.route("**/*", route)
                ctx.route_web_socket("**/*", lambda ws: ws.close())
                page = ctx.new_page()
                page.set_default_timeout(8000)
            except Exception:
                # A half-started browser cannot be reused, so the next action starts over.
                self.driver.stop()
                self.driver = None
                raise
            self.page = page
        page = self.page
        if op != "open":
            guard_site(page.url)
        if review and op in ("click", "fill", "scroll", "press"):
            before = page.url, page.locator("body").aria_snapshot(mode="ai")
            review(review_target(origin(page.url), args, before[1]))
            if before != (page.url, page.locator("body").aria_snapshot(mode="ai")):
                raise ValueError("Page changed during review. Inspect the page again.")
        if self.before_action and (self.background or op in ("open", "click", "fill", "scroll")):
            self.before_action()
        guard_site(args["url"] if op == "open" else page.url)
        if op == "open":
            # Static discovery needs only markup. Don't queue every attachment
            # and script behind the document in the serial transport.
            self.markup_only = bool(web_media.requested(args))
            try:
                if self.markup_only:
                    page.goto(
                        args["url"],
                        wait_until="domcontentloaded",
                        timeout=(MARKUP_TIMEOUT + 2) * 1000,
                    )
                else:
                    page.goto(args["url"], wait_until="domcontentloaded")
            finally:
                self.markup_only = False
        elif op == "click":
            page.locator("aria-ref=" + args["ref"] if "ref" in args else args["selector"]).click()
        elif op == "fill":
            page.locator("aria-ref=" + args["ref"] if "ref" in args else args["selector"]).fill(
                args["value"]
            )
        elif op == "press":
            page.locator("aria-ref=" + args["ref"]).press(args["key"])
        elif op == "scroll":
            page.mouse.wheel(0, int(args["pixels"]))
        elif op == "handoff":
            if not self.visible or not self.prompt:
                raise ValueError(
                    "Manual interaction requires a graphical display on the agent host."
                )
            page.bring_to_front()
            self.prompt("handoff", origin(page.url), lambda: page.wait_for_timeout(200))
        elif op != "inspect":
            raise ValueError("Unknown browser operation")
        guard_site(page.url)
        if self.remote:
            site = origin(page.url)
            self.offer(ManagedPage(page, site, self.guard_site) if site in self.allowed else None)
        if self.state_file:
            state = page.context.storage_state()
            with NamedTemporaryFile(mode="w", dir=self.state_file.parent, delete=False) as temp:
                json.dump(state, temp)
            os.replace(temp.name, self.state_file)
        text = page.locator("body").aria_snapshot(mode="ai")[:6000]
        if kind := web_media.requested(args):
            url = page.url
            site = origin(url)
            if site not in self.allowed:
                raise ValueError("Inspect an approved page first.")
            guard_site(site)
            scan = page.evaluate(web_media.SCAN, kind)
            guard_site(site)
            if page.url != url:
                raise ValueError("Page changed. Inspect the page again.")
            return web_media.observation(text, scan, args), None
        return text, page.screenshot(timeout=8000)

    def close(self):
        self.offer(None)
        if self.driver:
            self.driver.stop()
        self.transport.shutdown(wait=False, cancel_futures=True)
