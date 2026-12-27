"""Opt-in public network benchmark. See docs/development.md for scope."""

import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from playwright.sync_api import sync_playwright

from reflexio_agent.core.sessions import Session
from reflexio_agent.tools import web_media
from reflexio_agent.tools.browser import Browser, origin

PLOS = "https://journals.plos.org/plosbiology/article"
PAPER = PLOS + "?id=10.1371/journal.pbio.0030386"
PRODUCTS = "https://www.shopify.com/blog/ecommerce-photography"
MANUAL = "https://www.w3.org/WAI/WCAG21/Techniques/pdf/PDF1"
COMMONS = "https://commons.wikimedia.org/wiki/"
EXAMPLES = "https://interactive-examples.mdn.mozilla.net/media/"
# Expected assets are an external oracle, not input to the browser tool.
CASES = [
    ("image", "布谷鸟长什么样？", "", COMMONS + "Category:Cuculus_canorus"),
    ("image", "小米的商标长什么样？", "", COMMONS + "File:Xiaomi_logo_(2021-).svg"),
    (
        "image",
        "Navajo-Churro sheep",
        "",
        "https://upload.wikimedia.org/wikipedia/commons/6/68/Navajo_Churro_Sheep_%281332870989%29.jpg",
    ),
    (
        "image",
        "四角绵羊",
        "",
        "https://upload.wikimedia.org/wikipedia/commons/a/aa/Navajo_Churro_Sheep_%281333759576%29.jpg",
    ),
    (
        "image",
        "Brunch Punch",
        PRODUCTS,
        "https://cdn.shopify.com/s/files/1/0070/7032/files/image5_11341f7e-9dc0-4edc-9062-21b9248490e0.jpg",
    ),
    (
        "image",
        "Flat lay product photo of candles",
        PRODUCTS,
        "https://cdn.shopify.com/s/files/1/0070/7032/files/image17_68649472-7b6b-41b9-b148-a06a1cc710e4.jpg",
    ),
    (
        "audio",
        "公鸡打鸣",
        COMMONS + "File:Rooster_crowing.ogg",
        "https://upload.wikimedia.org/wikipedia/commons/transcoded/c/c5/Rooster_crowing.ogg/Rooster_crowing.ogg.mp3",
    ),
    ("audio", "小猪叫声", "", "https://cdn.freesound.org/previews/41/41528_108319-lq.mp3"),
    (
        "audio",
        "Common cuckoo",
        "",
        COMMONS + "File:Common_Cuckoo_%28Gj%C3%B8k%29_%28Cuculus_canorus%29"
        "_-_Sortland,_Norway_2023-07-14.mp3",
    ),
    (
        "audio",
        "Audio S1",
        PAPER,
        PLOS + "/file?type=supplementary&id=10.1371/journal.pbio.0030386.sa001",
    ),
    (
        "audio",
        "Audio S2",
        PAPER,
        PLOS + "/file?type=supplementary&id=10.1371/journal.pbio.0030386.sa002",
    ),
    (
        "document",
        "working example",
        MANUAL,
        "https://www.w3.org/WAI/WCAG21/working-examples/pdf-alt-entry-to-an-image/alt-entry-to-an-image.pdf",
    ),
    ("video", "HTML video example", "fixture", EXAMPLES + "cc0-videos/flower.mp4"),
    ("audio", "Private", "fixture", "https://printer.local/secret.wav"),
]


def local_model(root, model, case):
    """Measure selection separately from deterministic replay. No expected file in the prompt."""
    from reflexio_agent.cli import agent_main

    kind, title, page, url = case
    prompts = {
        "audio": f"请在 {page} 中找到 {title} 小鼠的叫声，放在聊天里直接听，说明处理方式。",
        "image": f"Show me the {title} product photograph from {page} here in chat.",
        "document": f"Give me the {title} PDF from {page} as a link.",
    }
    (root / "config.yaml").write_text(json.dumps({"browser_origins": [origin(page)]}))
    args = ["reflexio-agent", "ask", prompts[kind], "--json", "--session-key"]
    output = io.StringIO()
    with (
        patch.dict(
            os.environ,
            REFLEXIO_PROVIDER="openai",
            REFLEXIO_BASE_URL="http://127.0.0.1:11434/v1",
            REFLEXIO_MODEL=model,
            REFLEXIO_CALLS="4",
        ),
        patch.object(sys, "argv", args),
        patch("getpass.getpass", return_value="ollama"),
        contextlib.redirect_stdout(output),
    ):
        try:
            agent_main()
        except SystemExit:
            pass
    data = json.loads(output.getvalue())
    selected = {row["url"] for _, row in web_media.selections(data["events"])}
    if selected != {url}:
        raise ValueError("Incorrect selection")
    reply = next(e["data"] for e in data["events"] if e["kind"] == "assistant")
    # S5 is an unrelated distractor. A correct URL alone is not enough.
    if page == PAPER and re.search(r"sparrow|麻雀|沼泽雀|Audio S5", reply, re.I):
        raise ValueError("Unrelated recording in description")
    for link in re.findall(r"\]\(<?(https?://[^)>\s]+)", reply):
        if link not in {url, page}:
            raise ValueError("Unexpected link")
    return data["session"]


def seed(kind, title, page, url):
    s = Session(str(uuid4()))
    run = str(uuid4())
    s.add(run, "started", {})
    s.add(run, "user", title)
    target = url
    refs = {}
    if page:
        args = dict(op="open", media=kind, query=title, url=page)
        if page == "fixture":
            # Controlled observation, including a private link that must not be requested.
            result = web_media.observation(
                "", {"rows": [{"url": url, "kind": kind, "label": title}]}, args
            )
        else:
            browser = Browser([origin(page)])
            try:
                result, _ = browser.act(args)
            finally:
                browser.close()
        web_media.register(result, refs)
        s.add(run, "tool_result", {"tool": "browser", "result": result})
        if title != "Private":
            if result["media"][0]["url"] != url:
                raise ValueError("Wrong first result")
            target = result["media"][0]["ref"]
    # An ordinary standalone file page link should show the catalog thumbnail.
    embed = kind == "image" and not target.startswith(COMMONS + "File:")
    reply = ("!" if embed else "") + f"[{title}]({target})"
    resolved = web_media.expand(reply, refs)
    if url not in resolved:
        raise ValueError("Unexpected destination")
    s.add(run, "assistant", resolved)
    s.add(run, "finished", "complete")
    return s.id


# Silence only this test page, preserving real network, decode, start and clock.
PROBE = """
const base = AudioBufferSourceNode.prototype.start;
AudioBufferSourceNode.prototype.start = function(...args){
  const gain = this.context.createGain();
  gain.gain.value = 0;
  this.disconnect();
  this.connect(gain);
  gain.connect(this.context.destination);
  base.apply(this,args);
  window.probe = {source:this, start:this.context.currentTime};
};
"""


def check(page, session, address, case):
    kind, title, _, url = case
    unexpected = []

    def inspect(route):
        host = origin(route.request.url)
        if host not in {
            "https://cdn.shopify.com",
            "https://commons.wikimedia.org",
            "https://upload.wikimedia.org",
            "https://thumb.wikimedia.org",
            "https://interactive-examples.mdn.mozilla.net",
            "https://cdn.freesound.org",
            origin(address),
        }:
            unexpected.append(host)
            return route.abort()
        route.continue_()

    page.route(re.compile("^https?://"), inspect)
    page.set_default_timeout(18000)
    page.add_init_script(f"localStorage.session='{session}';" + PROBE)
    page.goto(address, wait_until="domcontentloaded")
    if page.viewport_size and page.viewport_size["width"] < 600:
        phone = Path(__file__).resolve().parents[1] / "ios" / "Reflexio"
        page.add_style_tag(path=str(phone / "Phone.css"))
    if title == "Private":
        page.locator(f'article a[href="{url}"]').wait_for()
        assert not page.locator(".audio-clip").count()
    elif kind == "audio":
        button = page.locator(".audio-clip button")
        button.wait_for()
        assert page.locator(".audio-clip a").get_attribute("href") == url
        assert not page.evaluate("!!window.probe")
        button.click()
        page.wait_for_function("""() => window.probe?.source.context.state === "running" &&
          probe.source.context.currentTime - probe.start > .1 &&
          probe.source.buffer.duration > .2""")
    elif kind == "video":
        page.locator(".video-clip button").click()
        page.wait_for_function('()=>document.querySelector(".video-clip video")?.currentTime>.1')
    elif kind == "image":
        page.wait_for_function('()=>document.querySelector(".photo-grid img")?.naturalWidth>20')
    else:
        assert page.locator("a.file-preview").get_attribute("href") == url
    assert not unexpected and page.locator("article").evaluate("a=>a.scrollWidth<=a.clientWidth")


def benchmark(root, capture, model=""):
    cases = [case for case in CASES if case[2] in {PAPER, PRODUCTS, MANUAL}] if model else CASES
    link = root / "link"
    command = (
        "from pathlib import Path; from reflexio_agent.interfaces.web import serve;"
        "serve(0, True, '', host_commands=False,"
        f"on_ready=lambda url:Path({str(link)!r}).write_text(url))"
    )
    server = subprocess.Popen([sys.executable, "-c", command], stdout=subprocess.DEVNULL)
    try:
        sessions = []
        for case in cases:
            try:
                sessions.append(local_model(root, model, case) if model else seed(*case))
                print(case[1], "selected", flush=True)
            except Exception as exc:
                print(case[1], "discovery failed", type(exc).__name__, flush=True)
                sessions.append(None)
        for _ in range(200):
            if link.exists():
                break
            time.sleep(0.1)
        address = link.read_text()
        failed = False
        with sync_playwright() as driver:
            for engine, width in [(driver.webkit, 390), (driver.chromium, 1280)]:
                browser = engine.launch()
                passed, total = Counter(), Counter()
                for index, (case, session) in enumerate(zip(cases, sessions, strict=True)):
                    category = "private" if case[1] == "Private" else case[0]
                    total[category] += 1
                    if not session:
                        continue
                    page = browser.new_page(
                        viewport={"width": width, "height": 844}, is_mobile=width < 600
                    )
                    try:
                        check(page, session, address, case)
                        if capture:
                            page.screenshot(path=str(capture / f"{engine.name}-{index}.png"))
                        passed[category] += 1
                        print(engine.name, case[1], "pass", flush=True)
                    except Exception as exc:
                        print(engine.name, case[1], type(exc).__name__, flush=True)
                    finally:
                        page.close()
                browser.close()
                scores = {k: passed[k] / total[k] for k in total}
                print(engine.name, json.dumps(scores), flush=True)
                failed |= any(
                    v < {"audio": 0.90, "image": 0.95}.get(k, 1) for k, v in scores.items()
                )
        return failed
    finally:
        server.terminate()
        server.wait(timeout=15)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--ollama", default="", metavar="MODEL")
    args = parser.parse_args()
    if args.capture:
        args.capture.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as folder:
        os.environ["REFLEXIO_HOME"] = folder
        sys.exit(int(benchmark(Path(folder), args.capture, args.ollama)))
