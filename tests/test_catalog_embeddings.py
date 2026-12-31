import json
import sqlite3
from contextlib import closing
from unittest.mock import Mock

import httpx
import pytest

from reflexio_agent.context import Catalog
from reflexio_agent.context import embeddings as embed
from reflexio_agent.context.search import search_catalog


@pytest.mark.unit
def test_unicode_keyword_search_includes_unsegmented_text():
    catalog = Catalog(
        {
            ("memory", "home"): "我住在加州森尼韦尔。",
            ("skills", "export"): "形式を指定して請求書を出力します。識別子はＡＢＣ-42。",
        },
        {},
    )
    assert "memory/home" in catalog.retrieve("森尼韦尔")
    assert "skills/export" in catalog.retrieve("請求書ABC-42")
    assert catalog.retrieve("résumé") == ""
    embedded_word = Catalog({("memory", "false-hit"): "prérésumépost"}, {})
    assert embedded_word.retrieve("résumé") == ""
    clipped = Catalog({("memory", "false-hit"): "one " * 49 + "prédrésumé" + " fin " * 160}, {})
    assert clipped.retrieve("ガ résumé") == ""
    dotted = Catalog({("memory", "false-hit"): "İstanbul"}, {})
    assert dotted.retrieve("請求 i") == ""
    late = Catalog({("memory", "mixed"): "Straße " * 200 + "我住在加州森尼韦尔。"}, {})
    mixed_query = "one two three four five six seven eight nine ten eleven twelve thirteen "
    mixed_query += "fourteen fifteen sixteen 森尼韦尔"
    assert "我住在加州森尼韦尔。" in late.retrieve(mixed_query)
    body = "x " * 225 + "請求書 " + "x " * 145 + "ｍｅｎｕ ｌｉｓｔ ｏｒｄｅｒ"
    excerpt = Catalog({("memory", "mixed"): body}, {}).retrieve("請求書 menu list order")
    assert "請求書" in excerpt and "ｍｅｎｕ ｌｉｓｔ ｏｒｄｅｒ" in excerpt
    body = "ｶﾞﾗｽ " + "Straße " * 100 + "ｶﾞﾗｽ " + "Straße " * 75 + "ｍｅｎｕ"
    excerpt = Catalog({("memory", "mixed"): body}, {}).retrieve("ガラス menu")
    assert "ｶﾞﾗｽ" in excerpt and "ｍｅｎｕ" in excerpt
    assert "親会社は㈱です" in Catalog({("memory", "company"): "親会社は㈱です"}, {}).retrieve("株")
    body = "x " * 50 + "ｍｅｎｕ " + "ｶﾞ" * 60 + "あ" * 473 + "請求" + "㌔" * 60
    excerpt = Catalog({("memory", "mixed"): body}, {}).retrieve("請求 menu")
    assert "請求" in excerpt and "ｍｅｎｕ" in excerpt


@pytest.mark.unit
def test_hybrid_results_keep_both_lexical_and_semantic_passages():
    later = "我住在上海。" + "记忆内容" * 95
    body = ("tool " + "b" * 50 + " ") * 35 + "hobbies: kayaking. " + "x " * 300 + later
    catalog = Catalog({("memory", "profile"): body}, {})
    result = catalog.retrieve("hobbies", semantic=[("memory", "profile", later)])
    assert "hobbies: kayaking" in result and later in result


@pytest.mark.integration
def test_semantic_catalog_cache_and_keyword_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setenv("REFLEXIO_MEMORY_EMBEDDING_KEY", "embedding-test-key")
    entries = {
        ("memory", "home"): "我住在加州森尼韦尔。",
        ("skills", "export"): "請求書を出力します。",
        ("tools", "internal"): "this tool is outside the searchable catalog",
    }
    from reflexio_agent.configuration import settings
    from reflexio_agent.models import Requests

    requests = Requests(
        settings({"calls": 1, "memory_embedding_url": "http://127.0.0.1:8072/v1"}), Mock(), Mock()
    )
    requests.ask = Mock()
    client = httpx.Client
    calls = []
    unavailable = False
    failing_document = False

    def mock_embeddings(request):
        assert request.headers["authorization"] == "Bearer embedding-test-key"
        assert request.url.path == "/v1/embeddings"
        payload = json.loads(request.content)
        assert payload["model"] == embed.MODEL
        calls.append(payload["input"])
        if unavailable or (failing_document and payload["input"][0].startswith("passage:")):
            return httpx.Response(503)
        data = []
        for index, text in enumerate(payload["input"]):
            vector = [0.0] * embed.WIDTH
            vector[int("export" in text or "請求書" in text)] = 1.0
            data.append({"index": index, "embedding": vector})
        return httpx.Response(200, json={"data": list(reversed(data))})

    monkeypatch.setattr(
        embed.httpx,
        "Client",
        lambda **options: client(transport=httpx.MockTransport(mock_embeddings), **options),
    )
    assert "memory/home: 我住在加州森尼韦尔。" in search_catalog(
        Catalog(entries, {}), requests, "Where am I based?"
    )
    assert len(calls) == 2
    assert calls[1] == [
        "passage: home\n我住在加州森尼韦尔。",
        "passage: export\n請求書を出力します。",
    ]
    assert "skills/export" in search_catalog(Catalog(entries, {}), requests, "invoice export")
    assert len(calls) == 3
    requests.ask.assert_not_called()

    failing_document = True
    entries["memory", "new"] = "The document batch is unavailable."
    assert "memory/home" in search_catalog(Catalog(entries, {}), requests, "Where am I based?")
    del entries["memory", "new"]
    failing_document = False

    entries["memory", "home"] = "我住在上海。"
    del entries["skills", "export"]
    result = search_catalog(Catalog(entries, {}), requests, "Where am I based?")
    assert "上海" in result and "森尼韦尔" not in result and "skills/export" not in result
    assert calls[-1] == ["passage: home\n我住在上海。"]
    with closing(sqlite3.connect(tmp_path / ".internal/indexes/memory-search.sqlite3")) as db:
        assert db.execute("SELECT count(*) FROM embeddings").fetchone() == (1,)

    unavailable = True
    assert "memory/home" in search_catalog(Catalog(entries, {}), requests, "上海")
    requests.config["memory_embedding_url"] = "http://localhost:abc/v1"
    assert "memory/home" in search_catalog(Catalog(entries, {}), requests, "上海")
    requests.config["memory_embedding_url"] = "http://127.0.0.1:8072/v1"
    requests.check.side_effect = InterruptedError("cancelled")
    with pytest.raises(InterruptedError):
        search_catalog(Catalog(entries, {}), requests, "Where am I based?")

    requests.check.side_effect = None
    requests.config["memory_embedding_url"] = "https://embedding.example.test/v1"
    before = len(calls)
    requests.left = 3
    assert "memory/home" in search_catalog(Catalog(entries, {}), requests, "上海")
    assert len(calls) == before
    unavailable = False
    requests.left = 5
    requests.ask.return_value = {"query": ""}
    search_catalog(Catalog(entries, {}), requests, "Where am I based?")
    requests.event.assert_any_call("request", {"purpose": "memory_embedding", "remaining": 4})
    requests.event.assert_called_with("request", {"purpose": "memory_embedding", "remaining": 3})
    assert requests.left == 3
    assert search_catalog(Catalog({}, {}), requests, "Where am I based?") == ""
    with closing(sqlite3.connect(tmp_path / ".internal/indexes/memory-search.sqlite3")) as db:
        assert db.execute("SELECT count(*) FROM embeddings").fetchone() == (0,)


@pytest.mark.unit
@pytest.mark.parametrize("bad", [[], [0.0] * embed.WIDTH, [float("inf")] * embed.WIDTH])
def test_invalid_embedding_is_rejected(bad):
    response = Mock()
    response.json.return_value = {"data": [{"index": 0, "embedding": bad}]}
    with pytest.raises(ValueError, match="Invalid"):
        embed._embed(Mock(post=Mock(return_value=response)), "unused", embed.MODEL, ["query: hi"])


@pytest.mark.unit
def test_embedding_endpoint_security():
    assert embed._endpoint("http://[::1]:8072/v1/") == "http://[::1]:8072/v1/embeddings"
    assert embed._endpoint("https://example.test/v1") == "https://example.test/v1/embeddings"
    with pytest.raises(ValueError, match="loopback HTTP or HTTPS"):
        embed._endpoint("http://example.test/v1")
