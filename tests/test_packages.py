"""Portable installation, independent comparison and failure recovery."""

import json
import runpy
from pathlib import Path

import pytest

from reflexio_agent.components import exchange, packages
from reflexio_agent.components.packages import fingerprint, mutate
from reflexio_agent.context import Catalog
from reflexio_agent.interfaces import locales, pages

pytestmark = pytest.mark.integration
EXAMPLES = Path(__file__).parents[1] / "examples/capabilities"


@pytest.fixture
def releases(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    return {item["name"]: item for item in runpy.run_path(str(EXAMPLES / "build.py"))["examples"]()}


def install(item):
    return mutate("install", item["name"], fingerprint(item), item)


def test_contract(releases, tmp_path):
    original = releases["weather-walk"]
    for bad in (
        dict(format=True),
        dict(parts={}),
        dict(parts={"tools": "x"}),
        dict(name="../escape"),
        dict(requires={"x": False}),
        dict(parent="not a hash"),
        dict(parts={"page": ""}),
        dict(
            parts={
                "skills": "---\nname: weather-walk\ndescription: title\n"
                "metadata: {type: rule}\n---\nforce"
            }
        ),
    ):
        with pytest.raises(ValueError):
            packages.validate({**original, **bad})
    path = tmp_path / "release"
    path.write_text(json.dumps(original))
    assert packages.read(path) == original
    link = tmp_path / "link"
    link.symlink_to(path)
    with pytest.raises(ValueError):
        packages.read(link)
    with pytest.raises(ValueError):
        mutate("install", "weather-walk", "stale", original)
    assert not packages.state()["installed"]


def test_language_and_dependency(releases):
    tag = dict(tag="sv", label="Svenska", messages={"Open {file}": "Öppna {file}"})
    for invalid in (
        dict(tag="en"),
        dict(tag="invalid"),
        dict(messages={}),
        dict(messages={"Open {file}": "Öppna"}),
        dict(extra=True),
    ):
        with pytest.raises(ValueError):
            packages.language({**tag, **invalid})
    item = {**releases["related"], "parts": {"language": tag}}
    board = {**releases["tasks-board"], "requires": {"related": 1}}
    with pytest.raises(ValueError, match="requires"):
        install(board)
    install(item)
    assert b"Svenska" in locales.locale_script()
    with pytest.raises(ValueError, match="language"):
        install({**item, "name": "other"})
    install(board)
    with pytest.raises(ValueError, match="requires"):
        mutate("disable", "related", fingerprint(item))
    with pytest.raises(ValueError):
        mutate("remove", "related", "stale")
    with pytest.raises(ValueError):
        mutate("rollback", "related", fingerprint(item))
    revoked = dict(releases=[], revoked=[fingerprint(item)])
    result = exchange.review_catalog(revoked, fingerprint(revoked))
    assert not any(entry["enabled"] for entry in result["installed"])
    assert b"Svenska" not in locales.locale_script()
    with pytest.raises(ValueError, match="revoked"):
        mutate("enable", "related", fingerprint(item))


def test_install_upgrade_rollback_and_local_conflict(releases, tmp_path, monkeypatch):
    a = releases["weather-walk"]
    name = a["name"]
    path = tmp_path / "skills" / name / "SKILL.md"
    with monkeypatch.context() as context:
        context.setattr(packages, "_replace_text", lambda *_: (_ for _ in ()).throw(OSError()))
        with pytest.raises(OSError):
            install(a)
        assert not path.exists()
    install(a)
    assert ("skills", name) in Catalog.load().entries
    b = {
        **a,
        "revision": 2,
        "parent": fingerprint(a),
        "parts": {"skills": a["parts"]["skills"] + "More."},
    }
    with pytest.raises(ValueError, match="newer"):
        install({**b, "parent": "0" * 64})
    install(b)
    assert path.read_text().endswith("More.")
    assert ("workflows", name) not in Catalog.load().entries
    mutate("rollback", name, fingerprint(b), previous=fingerprint(a))
    assert path.read_text() == a["parts"]["skills"]
    mutate("disable", name, fingerprint(a))
    assert not path.exists()
    mutate("enable", name, fingerprint(a))
    path.write_text("my local edit")
    with pytest.raises(ValueError, match="Local edits"):
        install(b)
    assert path.read_text() == "my local edit"
    path.write_text(a["parts"]["skills"])
    mutate("remove", name, fingerprint(a))
    assert not path.exists()


def test_paired_view_is_revision_bound(releases):
    page = releases["notes-board"]
    name = "@notes-board"
    install(page)
    assert name in pages.personal_names(host=True)
    assert name not in pages.personal_names(host=False)
    view = pages.personal(name, host=True)
    with pytest.raises(ValueError):
        pages.personal(name, host=False)
    pages.change("share", name, revision=view["revision"], shared=True)
    assert pages.personal(name, host=False)["interactive"]
    install({**page, "parts": {"page": "new page"}, "parent": fingerprint(page), "revision": 2})
    with pytest.raises(ValueError):
        pages.personal(name, host=False)
    with pytest.raises(ValueError):
        pages.change("share", name, revision=view["revision"], shared=True)


def test_independent_review_and_catalog(releases):
    item = releases["tasks-board"]
    for bad in (dict(releases=[item, item], revoked=[]), dict(releases=[], revoked=["bad"])):
        with pytest.raises(ValueError):
            exchange.review_catalog(bad, fingerprint(bad))
    feed = dict(releases=[item], revoked=[])
    with pytest.raises(ValueError, match="digest"):
        exchange.review_catalog(feed, "wrong")
    exchange.review_catalog(feed, fingerprint(feed))
    assert not packages.state()["installed"]
    assert mutate("install", "tasks-board", fingerprint(item))["installed"][0]["enabled"]
    better = {**item, "parts": {"page": "revised"}, "parent": fingerprint(item), "revision": 2}
    cases = [dict(input=["page"], expected="revised")]
    assert exchange.compare(better, item, cases)["improved"]
    assert not exchange.compare(better, item, cases + [dict(input=["page"], expected="old")])[
        "improved"
    ]
    with pytest.raises(ValueError):
        exchange.compare(item, better, cases)
    with pytest.raises(ValueError):
        exchange.compare(item, None, [])


@pytest.mark.docker
def test_real_retrieval_and_forgetting(releases, tmp_path):
    item = releases["related"]
    install(item)
    memory = tmp_path / "memory"
    memory.mkdir(exist_ok=True)
    for name, text in dict(
        alpha="Carmel [[beta]]", beta="Hotel [[gamma]]", gamma="Juniper"
    ).items():
        (memory / (name + ".md")).write_text(text)
    key = fingerprint(item)
    assert exchange.recall("related", "Carmel", key)["related"] == ["beta", "gamma"]
    (memory / "beta.md").unlink()
    assert not exchange.recall("related", "Carmel", key)["related"]
    assert all(
        exchange.compare(item, None, json.loads((EXAMPLES / "cases.json").read_text()))["passed"]
    )


def test_bad_retriever(releases, monkeypatch, tmp_path):
    item = releases["related"]
    install(item)
    with pytest.raises(ValueError):
        exchange.recall("related", "abc", "wrong")
    monkeypatch.setattr(
        exchange, "shell", lambda *_: dict(output="[[1234]]", returncode=0, exception_info="")
    )
    assert exchange.recall("related", "abc", fingerprint(item))["fallback"]
    monkeypatch.setattr(exchange, "shell", lambda *_: dict(returncode=1))
    with pytest.raises(ValueError):
        exchange.run("", [])
    (tmp_path / "config.yaml").write_text('component_modes: {memory: "off"}')
    with pytest.raises(ValueError, match="disabled"):
        exchange.recall("related", "abc", fingerprint(item))


def test_transfer(releases, tmp_path):
    from types import SimpleNamespace

    item = releases["notes-board"]
    path = tmp_path / "package.json"
    path.write_text(json.dumps(item))
    key = fingerprint(item)

    def operation(op, subject=path, **options):
        args = dict(
            operation=op, subject=str(subject), digest=key, baseline=None, cases=None, previous=None
        )
        return exchange.main(SimpleNamespace(**{**args, **options}))

    assert operation("inspect")["release"] == item
    assert operation("install")["installed"]
    assert operation("list")["installed"]
    assert operation("export", item["name"]) == item
    with pytest.raises(ValueError):
        operation("export", item["name"], digest="stale")
    with pytest.raises(ValueError):
        operation("promote")
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps([dict(input=["page"], expected="new page")]))
    assert not operation("evaluate", cases=cases)["passed"][0]
    with pytest.raises(ValueError):
        operation("promote", cases=cases)
    child = {**item, "revision": 2, "parent": key, "parts": {"page": "new page"}}
    candidate = tmp_path / "v2"
    candidate.write_text(json.dumps(child))
    args = dict(cases=cases, digest=fingerprint(child))
    with pytest.raises(ValueError):
        operation("promote", candidate, **args)
    with pytest.raises(ValueError):
        operation("promote", candidate, baseline=path, previous="wrong", **args)
    feed = operation("promote", candidate, baseline=path, previous=key, **args)
    assert feed == dict(releases=[child], revoked=[])
    catalog = tmp_path / "catalog"
    catalog.write_text(json.dumps(feed))
    assert operation("catalog", catalog, digest=None)["digest"] == fingerprint(feed)
    assert operation("catalog", catalog, digest=fingerprint(feed))["catalog"][0]["revision"] == 2
    assert not operation("remove", item["name"])["installed"]
    with pytest.raises(ValueError):
        operation("catalog", tmp_path)
    with pytest.raises(ValueError):
        operation("install", "")


def test_pinned_download(releases, monkeypatch):
    from contextlib import contextmanager

    import httpx

    feed = dict(releases=[releases["related"]], revoked=[])
    key = fingerprint(feed)
    url = "https://example.org/catalog.json"
    for endpoint in ("http://example.org/", "https://account@example.org/", url + "?secret"):
        with pytest.raises(ValueError):
            exchange.download(endpoint, key)
    data = json.dumps(feed).encode()

    @contextmanager
    def stream(method, address, **kwargs):
        assert method == "GET" and str(address) == url and not kwargs["trust_env"]
        yield httpx.Response(status, stream=httpx.ByteStream(data))

    monkeypatch.setattr(exchange.httpx, "stream", stream)
    status = 302
    with pytest.raises(ValueError):
        exchange.download(url, key)
    status = 200
    assert exchange.download(url, key)["catalog"][0]["name"] == "related"
    with pytest.raises(ValueError):
        exchange.download(url, "0" * 64)
    data = b"x" * 8_000_001
    with pytest.raises(ValueError, match="8 MB"):
        exchange.download(url, key)


def test_disabled_upgrade_stays_disabled(releases):
    original = releases["weather-walk"]
    install(original)
    mutate("disable", original["name"], fingerprint(original))
    upgraded = {**original, "revision": 2, "parent": fingerprint(original)}
    row = install(upgraded)["installed"][0]
    assert not row["enabled"]
    assert ("skills", original["name"]) not in Catalog.load().entries


def test_dependency_cycle_is_rejected(releases):
    a = releases["related"]
    b = {**releases["tasks-board"], "requires": {a["name"]: 1}}
    install(a)
    install(b)
    with pytest.raises(ValueError, match="cycle"):
        install({**a, "revision": 2, "parent": fingerprint(a), "requires": {b["name"]: 1}})
    mutate("remove", b["name"], fingerprint(b))


def test_windows_line_endings(releases):
    item = releases["weather-walk"]
    item["parts"]["skills"] = item["parts"]["skills"].replace("\n", "\r\n")
    install(item)
    assert not mutate("remove", item["name"], fingerprint(item))["installed"]


def test_rollback_target_must_match(releases):
    old = releases["related"]
    install(old)
    new = {**old, "revision": 2, "parent": fingerprint(old)}
    row = install(new)["installed"][0]
    assert row["rollback"] == packages.describe(old)
    for target in (None, "stale"):
        with pytest.raises(ValueError, match="rollback"):
            mutate("rollback", "related", fingerprint(new), previous=target)
    assert packages.active(packages.state())["related"] == new


def test_malformed_state_does_not_break_chat(releases):
    path = packages.state_path()
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text('{"installed":null}')
    assert b"interfaceLocales" in locales.locale_script()
    path.write_text(
        json.dumps(
            dict(
                installed={
                    "bad": None,
                    "notes-board": dict(
                        enabled=True,
                        current=releases["notes-board"],
                        previous=None,
                        generation="a" * 32,
                    ),
                },
                blocked=[],
                catalog={},
            )
        )
    )
    assert "@notes-board" in pages.personal_names(host=True)


def test_stale_catalog_approvals(releases):
    first = releases["notes-board"]
    name = first["name"]
    second = dict(first, revision=2, parent=fingerprint(first))
    feed = dict(releases=[second], revoked=[])
    exchange.review_catalog(feed, fingerprint(feed))
    install(first)
    mutate("remove", name, fingerprint(first))
    with pytest.raises(ValueError, match="installation changed"):
        mutate("update", name, fingerprint(second), previous=fingerprint(first))
    assert not packages.state()["installed"]
    install(first)
    with pytest.raises(ValueError, match="installation changed"):
        mutate("install", name, fingerprint(second))
    mutate("update", name, fingerprint(second), previous=fingerprint(first))
    assert packages.active(packages.state())[name] == second


def test_share_does_not_survive_replacement(releases):
    first = releases["notes-board"]
    name = first["name"]
    key = "@" + name
    second = dict(first, revision=2, parent=fingerprint(first))
    install(first)
    for action in ("remove", "rollback"):
        revision = pages.personal(key, host=True)["revision"]
        pages.change("share", key, revision=revision, shared=True)
        assert key in pages.personal_names(host=False)
        if action == "remove":
            mutate(action, name, fingerprint(first))
            install(first)
        else:
            install(second)
            assert key not in pages.personal_names(host=False)
            mutate(action, name, fingerprint(second), previous=fingerprint(first))
        assert key not in pages.personal_names(host=False)
        with pytest.raises(ValueError, match="changed"):
            pages.change("share", key, revision=revision, shared=True)


def test_metadata_update_respects_local_edits(releases, tmp_path):
    item = releases["weather-walk"]
    install(item)
    path = tmp_path / "skills" / item["name"] / "SKILL.md"
    path.write_text("my local edit")
    install(releases["notes-board"])
    with pytest.raises(ValueError, match="Local edits"):
        install(dict(item, revision=2, parent=fingerprint(item)))
    assert path.read_text() == "my local edit"


def test_export_unicode_round_trip(releases, tmp_path, monkeypatch, capsys):
    from reflexio_agent.cli import agent_main

    item = dict(releases["notes-board"], parts={"page": "文" * 150_000})
    install(item)
    monkeypatch.setattr(
        "sys.argv",
        ["reflexio-agent", "package", "export", item["name"], "--digest", fingerprint(item)],
    )
    agent_main()
    path = tmp_path / "review.json"
    path.write_text(capsys.readouterr().out)
    assert packages.read(path) == item


def test_revoked_actions(releases):
    first = releases["notes-board"]
    second = dict(first, revision=2, parent=fingerprint(first))
    install(first)
    install(second)
    for item in (first, second):
        feed = dict(releases=[], revoked=[fingerprint(item)])
        row = exchange.review_catalog(feed, fingerprint(feed))["installed"][0]
        assert row["revoked"] == (item == second)
        assert row["rollback"] is None
        if item == second:
            assert not packages.search("notes-board")


def test_identical_reinstall_invalidates_review(releases):
    item = releases["tasks-board"]
    name = item["name"]
    original = install(item)["installed"][0]
    mutate("remove", name, fingerprint(item))
    install(item)
    with pytest.raises(ValueError, match="installation changed"):
        mutate("remove", name, fingerprint(item), generation=original["generation"])
    assert packages.active(packages.state())[name] == item


def test_partial_language_keeps_factory_messages(releases):
    initial = locales.catalogs()["fr"]["messages"].copy()
    key = next(iter(k for k in initial if "{" not in k))
    pack = dict(tag="fr", label="Français", messages={key: "Mon texte"})
    install(dict(releases["related"], parts={"language": pack}))
    data = json.loads(locales.locale_script().decode().split(" = ", 1)[1].strip().removesuffix(";"))
    assert data["fr"]["messages"] == {**initial, key: "Mon texte"}
    assert locales.catalogs()["fr"]["messages"] == initial


def test_reject_truncated_results(monkeypatch):
    monkeypatch.setattr(
        exchange,
        "shell",
        lambda *_: dict(output="[[]]", returncode=0, exception_info="", truncated=True),
    )
    with pytest.raises(ValueError):
        exchange.run("", [dict(edges=[])])


def test_report_unconfirmed_cleanup(releases, monkeypatch):
    item = releases["related"]
    install(item)

    def failed(*_):
        raise RuntimeError("Docker could not confirm sandbox cleanup")

    monkeypatch.setattr(exchange, "shell", failed)
    with pytest.raises(RuntimeError, match="cleanup"):
        exchange.recall("related", "abc", fingerprint(item))


def test_portable_specialist(releases):
    role = {"subagents": "Check bounds.", "adapter": {"version": 1, "runtime": "claude"}}
    item = dict(releases["weather-walk"], parts=role)
    for invalid in (
        {"adapter": role["adapter"]},
        {**role, "adapter": {"version": 1, "runtime": "shell"}},
        {**role, "adapter": dict(role["adapter"], command="foo")},
        {**role, "subagents": "Review\n## Specialist memory\nPrivate"},
    ):
        with pytest.raises(ValueError):
            packages.validate(dict(item, parts=invalid))
    install(item)
    key = ("subagents", item["name"])
    assert Catalog.load().entries[key] == "Check bounds."
    mutate("disable", key[1], fingerprint(item))
    assert key not in Catalog.load().entries
