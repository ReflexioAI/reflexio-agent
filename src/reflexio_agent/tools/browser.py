from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def origin(url):
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme in {"http", "https"} else ""


class Browser:
    def __init__(self, origins):
        self.origins = set(origins)
        self.driver = None
        self.page = None

    def act(self, args):
        if not self.origins:
            raise ValueError("Set browser_origins in config.yaml first")
        if self.page is None:
            self.driver = sync_playwright().start()
            browser = self.driver.chromium.launch(env={})
            ctx = browser.new_context(service_workers="block", accept_downloads=False)
            ctx.route(
                "**/*",
                lambda r: r.continue_() if origin(r.request.url) in self.origins else r.abort(),
            )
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
