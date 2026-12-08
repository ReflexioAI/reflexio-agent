import asyncio
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import httpx
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from reflexio_agent.tools.chromium import ensure_chromium


def origin(url):
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme in {"http", "https"} else ""


FETCH_TIMEOUT = 8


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


def launch_browser(chromium):
    try:
        return chromium.launch(env={})
    except PlaywrightError as exc:
        if "Executable doesn't exist" not in str(exc):
            raise
    executable = ensure_chromium(chromium.executable_path)
    return chromium.launch(executable_path=executable, env={})


class Browser:
    def __init__(self, origins):
        self.transport = ThreadPoolExecutor(max_workers=1)
        self.origins = set(origins)
        self.driver = None
        self.page = None

    def act(self, args):
        if not self.origins:
            raise ValueError("Set browser_origins in config.yaml first")
        if self.page is None:
            self.driver = sync_playwright().start()
            try:
                browser = launch_browser(self.driver.chromium)
            except Exception:
                self.driver.stop()
                self.driver = None
                raise
            ctx = browser.new_context(service_workers="block", accept_downloads=False)

            def route(request):
                if origin(request.request.url) not in self.origins:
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
            self.page = ctx.new_page()
            self.page.set_default_timeout(8000)
        page = self.page
        op = args["op"]
        if op == "open":
            if origin(args["url"]) not in self.origins:
                raise ValueError("Origin is outside configured browser scope")
            page.goto(args["url"], wait_until="domcontentloaded")
        elif op == "click":
            page.locator(args["selector"]).click()
        elif op == "fill":
            page.locator(args["selector"]).fill(args["value"])
        elif op == "scroll":
            page.mouse.wheel(0, int(args["pixels"]))
        elif op != "inspect":
            raise ValueError("Unknown browser operation")
        return page.locator("body").aria_snapshot()[:6000], page.screenshot(timeout=8000)

    def close(self):
        if self.driver:
            self.driver.stop()
        self.transport.shutdown(wait=False, cancel_futures=True)
