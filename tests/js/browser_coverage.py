"""Collect Istanbul counters from instrumented pages, including documents replaced by navigation."""

import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from playwright.sync_api import Browser, Page


def pytest_sessionstart():
    from reflexio_agent.interfaces import connection

    expected = Path(os.environ["REFLEXIO_JS_ROOT"]) / "src"
    assert Path(connection.__file__).is_relative_to(expected), connection.__file__


@pytest.fixture(autouse=True)
def collect_browser_coverage(monkeypatch):
    directory = Path(os.environ["REFLEXIO_JS_DATA"])
    prefix = "reflexio-coverage-" + uuid4().hex + ":"
    seen = set()
    goto = Page.goto
    close = Browser.close

    def save(message):
        if message.text.startswith(prefix):
            document, _, snapshot = message.text[len(prefix) :].partition(":")
            # Each document emits cumulative counters. Keep its most recent snapshot.
            if len(document) == 32 and all(c in "0123456789abcdef" for c in document):
                (directory / (document + ".json")).write_text(snapshot)

    def start(page, *args, **kwargs):
        if page not in seen:
            seen.add(page)
            page.on("console", save)
            page.add_init_script(
                """
                (() => {
                    const bytes = crypto.getRandomValues(new Uint8Array(16));
                    const id = Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
                    function flush() {
                        const counters = window.__coverage__;
                        if (counters) console.debug(PREFIX + id + ":" + JSON.stringify(counters));
                    }
                    window.flushTestCoverage = flush;
                    for (const event of ["click", "input", "keydown", "focusout"]) {
                        addEventListener(event, () => queueMicrotask(flush));
                    }
                    addEventListener("pagehide", flush);
                    addEventListener("load", flush);
                    // Some tests terminate the browser driver without a pagehide event.
                    setInterval(flush, 500);
                })();
            """.replace("PREFIX", json.dumps(prefix))
            )
        return goto(page, *args, **kwargs)

    def finish(browser, *args, **kwargs):
        for context in browser.contexts:
            for page in context.pages:
                page.evaluate("window.flushTestCoverage?.()")
        return close(browser, *args, **kwargs)

    monkeypatch.setattr(Page, "goto", start)
    monkeypatch.setattr(Browser, "close", finish)
