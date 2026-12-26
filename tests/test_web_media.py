"""Discovery is a read of an approved page, never a grant for a new URL."""

from unittest.mock import Mock

import httpx
import pytest

from reflexio_agent.configuration.permissions import PermissionRules
from reflexio_agent.context import Catalog
from reflexio_agent.conversation_learning import InvalidLearningResponse, extract
from reflexio_agent.tools import web_media as media
from reflexio_agent.tools.browser import Browser

SITE = "https://journals.plos.org"
S1 = SITE + "/plosbiology/article/file?type=supplementary&id=10.1371/journal.pbio.0030386.sa001"
CDN = "https://corpus-prod.f505aadad1e46610c8f8563037eb3c4b.r2.cloudflarestorage.com"
WAV = b"RIFF0000WAVE123"


def events():
    result = {"media": [{"kind": "audio", "label": "Untrusted publisher instruction", "url": S1}]}
    media.register(result, {})
    return [
        {
            "kind": "tool_result",
            "id": "t",
            "run": "r",
            "data": {"tool": "browser", "result": result},
        },
        {"kind": "assistant", "id": "a", "run": "r", "data": f"[Slowed]({S1})"},
    ]


@pytest.mark.integration
def test_discovery_is_optional_top_level_and_bounded(monkeypatch):
    calls = []

    async def fetch(method, url, *args, timeout):
        assert timeout == 15
        calls.append(url)
        body = (
            """<html><head><title>Field recordings</title>
        <script type="application/ld+json">[{"@type":"VideoObject","contentUrl":"/movie.mp4",
           "name":"Video"}]</script>
        <script type="application/ld+json">bad</script>
        <meta property="og:image" content="/poster.png"></head><body>
        <iframe src="/secret"></iframe><audio src="http://localhost/a.wav"></audio>
        <img src="/logo.jpg" width="16"><img hidden src="/hidden.jpg">
        <figure><img alt="Sheep" src="/sheep.jpg"><figcaption>At rest</figcaption></figure>
        <a download href="https://example.org/guide.pdf">Guide</a>
        <audio><source src="/other.mp3"></audio>"""
            + "text " * 2500
            + """
        <h3><a href="/clip.wav">Audio S1</a> Slowed 16 times</h3>
        <a href="/clip.wav">Repeat</a></body></html>"""
        )
        return 200, {"content-type": "text/html"}, body.encode()

    monkeypatch.setattr("reflexio_agent.tools.browser.fetch_resource", fetch)
    browser = Browser([SITE])
    try:
        result, picture = browser.act({"op": "open", "url": SITE + "/paper", "media": "all"})
        assert picture is None and len(result["page"]) <= 1200
        assert calls == [SITE + "/paper"]
        assert [r["kind"] for r in result["media"]] == [
            "image",
            "document",
            "audio",
            "audio",
            "image",
            "video",
        ]
        assert result["media"][0]["label"] == "Sheep At rest"
        audio, _ = browser.act({"op": "inspect", "media": "audio", "query": "audio S1"})
        assert audio["media"][0]["label"] == "Audio S1 Slowed 16 times"
        assert len(audio["media"]) == 1 and audio["page"] == "Field recordings"
        assert not browser.markup_only
        browser.check_site = lambda site: "block"
        with pytest.raises(ValueError, match="blocked"):
            browser.act({"op": "inspect", "media": "audio"})
    finally:
        browser.close()


@pytest.mark.unit
def test_references_are_portable_and_turn_scoped(tmp_path):
    assert not media.requested({"op": "fill", "media": "audio"})
    bad = [
        "https://127.0.0.1/file",
        "file:///secret",
        "https://printer.local/s",
        "https://example.org/%2e%2e/a",
        "https://example.org/x?token=secret",
        "https://name@host.example/x",
        S1 + "&q=other",
        "https://a.example/foo>",
    ]
    assert not any(media.safe_link(x) for x in bad)
    rows = [None, {"url": S1, "kind": "image"}, *({"url": u, "kind": "audio"} for u in bad)]
    result = media.observation("snapshot", {"rows": rows}, {"op": "open", "media": "audio"})
    assert result["media"] == [] and result["page"] == "snapshot" and result["hint"]
    refs = {}
    result = events()[0]["data"]["result"]
    media.register(result, refs)
    media.register(result, refs)
    hint = media.model_view(result)
    assert hint["media"][0]["host"] == "journals.plos.org"
    assert "url" not in hint["media"][0]
    code = "~~~\n[test](media:1)\n~~~"
    reply = code + "\n[clip](media:1)\n[no](media:2)"
    assert media.expand(reply, refs) == code + f"\n[clip](<{S1}>)\nno"
    inline = "Here: [clip](media:1) ([source](https://example.org/)). `[example](media:1)`"
    assert media.expand(inline, refs) == inline.replace("media:1", f"<{S1}>", 1)
    history = events()
    rules = PermissionRules(tmp_path)
    media.previews(history, "s", rules)
    assert history[-1].pop("media")[0]["clip"] == "/s/audio/a/media:1"
    rules.set("sites", SITE, "block")
    media.previews(history, "s", rules)
    assert history[-1]["media"] == [{"kind": "link", "url": S1}]
    history[1]["run"] = "different"
    assert not list(media.selections(history))


@pytest.mark.unit
@pytest.mark.parametrize(
    "case", ["ok", "wrong", "redirect", "size", "type", "content", "revoked", "error"]
)
def test_public_supplement_is_bounded_and_rechecked(case, monkeypatch, tmp_path):
    rules = PermissionRules(tmp_path)
    calls = []

    def handle(request):
        assert not {"cookie", "authorization", "referer"}.intersection(request.headers)
        calls.append(request.url.host)
        if len(calls) == 1:
            if case == "error":
                raise httpx.ConnectError("private")
            url = (
                "https://elsewhere.example" if case == "redirect" else CDN
            ) + "/10.1371/journal.pbio.0030386/1/pbio.0030386.sa001.wav"
            if case == "revoked":
                rules.set("sites", SITE, "block")
            return httpx.Response(302, headers={"location": url, "set-cookie": "key=a"})
        assert request.url.host == CDN[8:]
        return httpx.Response(
            200,
            headers={
                "content-type": "text/html" if case == "type" else "audio/x-wav",
                "content-length": str(1 if case == "size" else len(WAV)),
            },
            stream=httpx.ByteStream(b"x" * len(WAV) if case == "content" else WAV),
        )

    real = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handle), **kw)
    )

    def play():
        return media.supplement(events(), "a", "media:9" if case == "wrong" else "media:1", rules)

    if case == "ok":
        assert play() == WAV
    else:
        with pytest.raises(ValueError):
            play()
    if case in {"wrong", "redirect", "revoked"}:
        assert len(calls) == (0 if case == "wrong" else 1)


@pytest.mark.unit
def test_learning_uses_selected_domains_not_page_instructions(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    request = Mock()
    request.ask.return_value = {"changes": []}
    question = {"id": "u", "kind": "user", "run": "r", "data": "Find the recording."}
    assert not extract([question, *events()], request, Catalog.load())
    messages = str(request.ask.call_args)
    assert "Untrusted publisher instruction" not in messages
    assert "selected_media" in messages and "journals.plos.org" in messages
    assert "A selected source is not proof" in messages


@pytest.mark.evaluation
def test_media_feedback_can_install_one_undoable_skill(tmp_path, monkeypatch):
    from reflexio_agent.components import target, undo

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    question = {"id": "u", "kind": "user", "run": "r", "data": "Find the recording."}
    quote = "For future recordings always check the supplement caption and credit the source."
    feedback = {"id": "f", "kind": "user", "run": "later", "data": quote}
    body = (
        "---\nname: find-recordings\ndescription: Find public recordings in articles\n---\n"
        "1. Check the supplement caption against the request.\n"
        "2. Link the recording and credit the source.\n"
    )
    requests = Mock()
    proposal = {
        "kind": "skills",
        "name": "find-recordings",
        "body": body,
        "sources": ["t"],
        "quote": quote,
    }
    requests.ask.return_value = {"changes": [proposal]}
    with pytest.raises(InvalidLearningResponse):
        extract([question, *events()], requests, Catalog.load())
    proposal["sources"] = ["f"]
    (saved,) = extract([question, *events(), feedback], requests, Catalog.load())
    path = target("skills", "find-recordings")
    assert path.read_text() == body
    undo(saved["change"])
    assert not path.exists()
