"""Collect Istanbul counters from instrumented pages, including documents replaced by navigation."""

import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from playwright.sync_api import Browser, BrowserContext, Error, Page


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
    close_context = BrowserContext.close
    close_page = Page.close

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
                    let previous;
                    function flush() {
                        const counters = window.__coverage__;
                        if (!counters) return;
                        // The instrumentation step already has the source maps.
                        const hits = {};
                        for (const [file, {s, f, b}] of Object.entries(counters)) {
                            hits[file] = {s, f, b};
                        }
                        const snapshot = JSON.stringify(hits);
                        if (snapshot === previous) return;
                        previous = snapshot;
                        console.debug(PREFIX + id + ":" + snapshot);
                    }
                    window.flushTestCoverage = flush;
                    // Navigation can discard the last console message from pagehide.
                    for (const event of ["click", "input", "keydown", "focusout"]) {
                        addEventListener(event, () => queueMicrotask(flush));
                    }
                    addEventListener("pagehide", flush);
                    addEventListener("load", flush);
                    setInterval(flush, 500);
                })();
            """.replace("PREFIX", json.dumps(prefix))
            )
        return goto(page, *args, **kwargs)

    # Explicit closes can skip pagehide. Capture the final counters before teardown.
    def flush(page):
        if page in seen and not page.is_closed():
            try:
                page.evaluate("window.flushTestCoverage?.()")
            except Error as exc:
                # A revoked tab can redirect while closing. The previous document
                # has its own snapshots. Flush the replacement after navigation.
                if "Execution context was destroyed" not in str(exc):
                    raise
                page.wait_for_load_state("domcontentloaded")
                page.evaluate("window.flushTestCoverage?.()")

    def finish_page(page, *args, **kwargs):
        try:
            flush(page)
        finally:
            close_page(page, *args, **kwargs)

    def finish_context(context, *args, **kwargs):
        try:
            for page in context.pages:
                flush(page)
        finally:
            close_context(context, *args, **kwargs)

    def finish(browser, *args, **kwargs):
        try:
            for context in browser.contexts:
                for page in context.pages:
                    flush(page)
        finally:
            close(browser, *args, **kwargs)

    monkeypatch.setattr(Page, "goto", start)
    monkeypatch.setattr(Page, "close", finish_page)
    monkeypatch.setattr(BrowserContext, "close", finish_context)
    monkeypatch.setattr(Browser, "close", finish)
