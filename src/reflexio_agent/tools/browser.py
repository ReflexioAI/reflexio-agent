import asyncio
import json
import os
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import httpx
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from reflexio_agent.tools.chromium import ensure_chromium


def origin(url):
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme in {"http", "https"} else ""


FETCH_TIMEOUT = 8


def display_available():
    """Whether the agent host can show a browser window for manual interaction."""
    return sys.platform in {"darwin", "win32"} or bool(os.getenv("DISPLAY"))


def failure(exc):
    """Describe a failed page action for the model, without Playwright's call log."""
    reason = " ".join(str(exc).split("Call log:")[0].split())[:300].rstrip(". ")
    return f"Browser action failed: {reason}. Inspect the page before retrying."


async def fetch_resource(method, url, headers, content, *, timeout: float = FETCH_TIMEOUT):
    async with asyncio.timeout(timeout), httpx.AsyncClient(trust_env=False) as client:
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
    executable = ensure_chromium(chromium.executable_path)
    return chromium.launch(executable_path=executable, **options)


class Browser:
    def __init__(self, origins, *, prompt=None, state_file=None, remote=False):
        self.transport = ThreadPoolExecutor(max_workers=1)
        self.origins = set(origins)
        self.allowed = set(origins)
        self.paired: Callable | None = None
        self.remote = remote
        self.prompt = prompt
        self.state_file = state_file
        self.visible = bool(prompt and display_available())
        self.driver = None
        self.page = None

    def act(self, args, *, review=None):
        if self.paired and review:
            return self.paired(args, review=review)
        if self.paired:
            return self.paired(args)
        op = args["op"]
        if op == "open":
            site = origin(args["url"])
            if not site or not urlsplit(site).hostname or urlsplit(site).username is not None:
                raise ValueError("Open an HTTP or HTTPS URL without credentials.")
            if site not in self.allowed:
                if not self.prompt:
                    raise ValueError("Origin is outside configured browser scope")
                self.prompt("allow", site, None)
                self.allowed.add(site)
        if not self.allowed:
            raise ValueError("Set browser_origins in config.yaml first")
        if self.page is None:
            from reflexio_agent.tools.mac_control import desktop_locked

            if self.visible and desktop_locked():
                self.visible = False
            self.driver = sync_playwright().start()
            try:
                browser = launch_browser(self.driver.chromium, visible=self.visible)
                state = (
                    json.loads(self.state_file.read_text())
                    if self.state_file and self.state_file.exists()
                    else None
                )
                ctx = browser.new_context(
                    service_workers="block", accept_downloads=False, storage_state=state
                )

                def route(request):
                    if origin(request.request.url) not in self.allowed:
                        return request.abort()
                    req = request.request
                    headers = req.all_headers()
                    headers["accept-encoding"] = "identity"
                    try:
                        future = self.transport.submit(
                            asyncio.run,
                            fetch_resource(req.method, req.url, headers, req.post_data_buffer),
                        )
                        status, forwarded, body = future.result(timeout=FETCH_TIMEOUT + 1)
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
        if review and op in ("click", "fill", "scroll"):
            before = page.url, page.locator("body").aria_snapshot(mode="ai")
            review(origin(page.url))
            if before != (page.url, page.locator("body").aria_snapshot(mode="ai")):
                raise ValueError("Page changed during review. Inspect the page again.")
        if op == "open":
            page.goto(args["url"], wait_until="domcontentloaded")
        elif op == "click":
            page.locator("aria-ref=" + args["ref"] if "ref" in args else args["selector"]).click()
        elif op == "fill":
            page.locator("aria-ref=" + args["ref"] if "ref" in args else args["selector"]).fill(
                args["value"]
            )
        elif op == "scroll":
            page.mouse.wheel(0, int(args["pixels"]))
        elif op == "verify":
            site = origin(page.url)
            if not self.remote or not self.prompt or site not in self.allowed:
                raise ValueError("Verification needs a paired chat and an approved site.")
            self.prompt("verify", site, None, page=page)
        elif op == "handoff":
            if not self.visible or not self.prompt:
                raise ValueError(
                    "Manual interaction requires a graphical display on the agent host."
                )
            page.bring_to_front()
            self.prompt("handoff", origin(page.url), lambda: page.wait_for_timeout(200))
        elif op != "inspect":
            raise ValueError("Unknown browser operation")
        if self.state_file:
            state = page.context.storage_state()
            with NamedTemporaryFile(mode="w", dir=self.state_file.parent, delete=False) as temp:
                json.dump(state, temp)
            os.replace(temp.name, self.state_file)
        return page.locator("body").aria_snapshot(mode="ai")[:6000], page.screenshot(timeout=8000)

    def close(self):
        if self.driver:
            self.driver.stop()
        self.transport.shutdown(wait=False, cancel_futures=True)
