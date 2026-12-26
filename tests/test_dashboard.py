import re
from html import unescape

import pytest

from reflexio_agent.interfaces import dashboard
from reflexio_agent.interfaces.rich_reply import render_tool_source


@pytest.mark.unit
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            r'{"endpoint":"first", "endpoint":[1e-1000,{},[],"\u003c\" [ ] { }"]}',
            '{\n  "endpoint": "first",\n  "endpoint": [\n    1e-1000,\n    {},\n    [],\n'
            r'    "\u003c\" [ ] { }"' + "\n  ]\n}",
        ),
        ("[" * 150 + "0" + "]" * 150, "[" * 150 + "0" + "]" * 150),
    ],
)
def test_tool_source_preserves_tokens_and_limits_indentation(source, expected):
    highlighted = render_tool_source(source, generated=True)
    assert unescape(re.sub(r"<[^>]+>", "", highlighted)) == expected


@pytest.mark.unit
@pytest.mark.parametrize("source", ["printf $'\\1\\7\\", r"printf $'\1\7'", "grep 'done$' file"])
def test_tool_source_highlights_partial_and_complete_shell_quotes(source):
    highlighted = render_tool_source(source, generated=False)
    assert 'class="s1"' in highlighted
    assert unescape(re.sub(r"<[^>]+>", "", highlighted)) == source


@pytest.mark.unit
def test_dashboard_skips_oversized_and_non_file_memories(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "small.md").write_text("Prefers tea")
    (memory / "large.md").write_bytes(b"x" * (dashboard.MAX_BODY + 1))
    (memory / "folder.md").mkdir()
    assert [item["name"] for item in dashboard.entries("memory")] == ["small"]
    assert dashboard.entry("memory", "large", "installed") is None
    assert dashboard.entry("memory", "folder", "installed") is None
    item = dashboard.entry("memory", "small", "installed")
    assert item is not None and item["body"] == "Prefers tea"


@pytest.mark.unit
def test_dashboard_rejects_a_memory_that_grows_while_being_read(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    path = tmp_path / "memory" / "notes.md"
    path.parent.mkdir()
    path.write_text("short")

    class ConcurrentWriter:
        """Model another process appending between the size check and the read."""

        def stat(self):
            info = path.stat()
            path.write_bytes(b"x" * (dashboard.MAX_BODY + 1))
            return info

        def open(self, mode):
            return path.open(mode)

    monkeypatch.setattr(dashboard, "target", lambda kind, name: ConcurrentWriter())
    assert dashboard.entry("memory", "notes", "installed") is None
    assert dashboard.entry("memory", "notes", "installed", detail=False) is None


def _session(home, events, *, title=None, mtime=None):
    """Write a session journal from (kind, data, seconds) tuples and return its ID."""
    import json
    import os
    import uuid

    identity = str(uuid.uuid4())
    folder = home / "sessions" / identity
    folder.mkdir(parents=True)
    lines = [
        json.dumps({"seq": n, "run": "r", "kind": kind, "data": data, "time": moment})
        for n, (kind, data, moment) in enumerate(events, 1)
    ]
    (folder / "events.jsonl").write_text("\n".join(lines) + "\n")
    if title:
        (folder / "title.txt").write_text(title)
    if mtime is not None:
        os.utime(folder / "events.jsonl", (mtime, mtime))
    return identity


@pytest.mark.unit
def test_session_rows_summarize_journals_and_skip_unusable_folders(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    chat = _session(
        tmp_path,
        [
            ("started", {"model": "gpt-5.5", "command": "/weekly"}, 100),
            ("user", "  Plan   my week ", 101),
            ("tool_started", "calendar", 102),
            ("assistant", "Here is a plan.", 103),
            ("started", {"model": 5}, 200),
            ("user", "Thanks", 201),
        ],
        mtime=300,
    )
    journal = tmp_path / "sessions" / chat / "events.jsonl"
    with journal.open("a") as stream:
        stream.write("not json\n")
        stream.write('{"kind": "user"}\n')
        stream.write('{"kind": "user", "data": "partial", "time": 400}')  # Still being written.
    __import__("os").utime(journal, (300, 300))
    command = _session(
        tmp_path, [("started", {"command": "/digest"}, 50)], title="Digest", mtime=60
    )
    _session(tmp_path, [("tool_started", "weather", 10)])  # No text: not listed.
    failed = _session(tmp_path, [("started", {}, 5), ("finished", "RuntimeError", 6)], mtime=50)
    deleted = _session(tmp_path, [("user", "Gone", 10)])
    (tmp_path / "sessions" / deleted / "deleted").touch()
    (tmp_path / "sessions" / "not-a-uuid").mkdir()
    (tmp_path / "sessions" / str(__import__("uuid").uuid4())).mkdir()  # No journal.

    rows = dashboard.session_rows()
    assert [row["id"] for row in rows] == [chat, command, failed]
    assert rows[2]["preview"] == "RuntimeError"
    first = rows[0]
    assert first["title"] == "Plan my week"
    assert first["model"] == "gpt-5.5"
    assert (first["created_ms"], first["updated_ms"]) == (100_000, 300_000)
    assert (first["turns"], first["tools"]) == (2, 1)
    assert first["messages"] == [101_000, 201_000] and first["tool_times"] == [102_000]
    assert rows[1]["title"] == "Digest" and rows[1]["preview"] == "/digest"

    # An unchanged journal is read once; a deleted session leaves the cache.
    monkeypatch.setattr(dashboard.json, "loads", lambda line: pytest.fail("journal reread"))
    assert dashboard.session_rows()[0]["turns"] == 2
    (tmp_path / "sessions" / command / "deleted").touch()
    assert [row["id"] for row in dashboard.session_rows()] == [chat, failed]
    assert not any(command in path for path in dashboard._journals)


@pytest.mark.unit
def test_session_pages_filter_sort_and_count(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    alpha = _session(
        tmp_path,
        [("started", {"model": "a"}, 1), ("user", "alpha", 1), ("user", "again", 2)],
        title="Alpha",
        mtime=1_000,
    )
    beta = _session(tmp_path, [("started", {"model": "b"}, 1), ("user", "beta", 1)], mtime=2_000)
    gamma = _session(tmp_path, [("user", "gamma", 1)], title="Gamma", mtime=3_000)
    (tmp_path / "sessions" / gamma / "archived").touch()
    (tmp_path / ".internal/state/pins").mkdir(parents=True)
    (tmp_path / ".internal/state/pins" / beta).touch()

    def ids(**params):
        return [row["id"] for row in dashboard.matches("sessions", params)]

    assert ids() == [beta, alpha]
    assert ids(status="archived") == [gamma]
    assert ids(status="pinned") == [beta]
    assert ids(status="all") == [gamma, beta, alpha]
    assert ids(status="bogus") == [beta, alpha]
    assert ids(model="a") == [alpha]
    assert ids(q=alpha[:8].upper()) == [alpha]
    assert ids(q="BETA") == [beta]
    assert ids(status="all", **{"from": "1500000", "to": "2500000"}) == [beta]
    assert ids(status="all", **{"from": "nan", "to": "inf"}) == [gamma, beta, alpha]
    assert ids(status="all", sort="oldest") == [alpha, beta, gamma]
    assert ids(status="all", sort="name") == [alpha, beta, gamma]
    assert ids(status="all", sort="turns")[0] == alpha

    result = dashboard.page("sessions", {"status": "all", "offset": "1", "limit": "1"})
    assert result["matched"] == 3
    assert [row["id"] for row in result["items"]] == [beta]
    assert "messages" not in result["items"][0] and "tool_times" not in result["items"][0]
    assert result["stats"] == {"sessions": 3, "turns": 4, "tools": 0}
    assert result["models"] == ["a", "b"]
    assert len(dashboard.page("sessions", {"limit": "x"})["items"]) == 2


@pytest.mark.unit
def test_component_pages_list_installed_and_generated_items(tmp_path, monkeypatch):
    import os

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    installed = tmp_path / "tools" / "lookup" / "tool.sh"
    installed.parent.mkdir(parents=True)
    installed.write_text("echo hi")
    os.utime(installed, (1_000, 1_000))
    (tmp_path / "tools" / "weather.json").write_text("{}")
    rows = dashboard.matches("tools", {})
    assert [row["id"] for row in rows] == ["generated/weather", "installed/lookup"]
    assert [r["id"] for r in dashboard.matches("tools", {"source": "installed"})] == [
        "installed/lookup"
    ]
    assert [r["id"] for r in dashboard.matches("tools", {"q": "WEA"})] == ["generated/weather"]
    assert [r["name"] for r in dashboard.matches("tools", {"sort": "name"})] == [
        "lookup",
        "weather",
    ]
    result = dashboard.page("tools", {"to": "2000000"})
    assert [row["name"] for row in result["items"]] == ["lookup"]
    assert result["stats"]["total"] == 2 and result["stats"]["recent"] == 1
    assert result["stats"]["latest_ms"] == rows[0]["updated_ms"]
    assert dashboard.page("skills", {})["stats"] == {"total": 0, "recent": 0, "latest_ms": None}


@pytest.mark.unit
def test_overview_reports_recent_activity_times(tmp_path, monkeypatch):
    import time

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    now = time.time()
    _session(
        tmp_path,
        [
            ("user", "old", now - 500 * 86_400),
            ("user", "new", now - 60),
            ("tool_started", "x", now),
        ],
    )
    _session(tmp_path, [("user", "recent", now - 30)])
    (tmp_path / "memory").mkdir()
    (tmp_path / "memory" / "notes.md").write_text("Prefers tea")
    data = dashboard.overview()
    assert len(data["sessions"]) == 1  # The other session started too long ago.
    assert len(data["messages"]) == 2 and len(data["tools"]) == 1
    assert len(data["components"]["memory"]) == 1 and data["components"]["skills"] == []


@pytest.mark.unit
def test_delete_removes_sessions_and_reports_busy_ones(tmp_path, monkeypatch):
    from filelock import Timeout

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    keep = _session(tmp_path, [("user", "keep", 1)], title="Keep")
    drop = _session(tmp_path, [("user", "drop", 1)], title="Drop")
    busy = _session(tmp_path, [("user", "busy", 1)], title="Busy")
    real = dashboard.change_session

    def change(identity, action):
        if identity == busy:
            raise Timeout("run.lock")
        return real(identity, action)

    monkeypatch.setattr(dashboard, "change_session", change)
    result = dashboard.delete("sessions", [drop, drop, busy, "nope"])
    assert result == {"deleted": [drop], "skipped": [busy, "nope"]}
    assert (tmp_path / "sessions" / drop / "deleted").exists()
    assert dashboard.delete("sessions", params={"q": "keep"}) == {"deleted": [keep], "skipped": []}


@pytest.mark.unit
def test_delete_removes_components_by_source(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    skill = tmp_path / "skills" / "weekly" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("Review the week.")
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "weather.json").write_text("{}")
    (tmp_path / "memory").mkdir()
    (tmp_path / "memory" / "notes.md").write_text("Prefers tea")

    assert dashboard.delete("skills", ["installed/weekly"])["deleted"] == ["installed/weekly"]
    assert not skill.parent.exists()
    assert dashboard.delete("tools", params={"source": "generated"})["deleted"] == [
        "generated/weather"
    ]
    assert not (tmp_path / "tools" / "weather.json").exists()
    assert dashboard.delete("memory", ["installed/notes"])["deleted"] == ["installed/notes"]
    assert not (tmp_path / "memory" / "notes.md").exists()
    rejected = ["generated/notes", "other/notes", "installed/missing", "installed/../x"]
    assert dashboard.delete("memory", rejected) == {"deleted": [], "skipped": rejected}


@pytest.mark.unit
def test_filtered_delete_refuses_a_changed_selection_and_search_reads_messages(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    first = _session(tmp_path, [("user", "Hello", 1), ("assistant", "We talked about Kyoto", 2)])
    _session(tmp_path, [("user", "x" * dashboard.SEARCH_TEXT + " hidden", 1)])
    assert [row["id"] for row in dashboard.matches("sessions", {"q": "kyoto"})] == [first]
    assert dashboard.matches("sessions", {"q": "hidden"}) == []
    assert "text" not in dashboard.page("sessions", {})["items"][0]
    with pytest.raises(dashboard.StaleSelection):
        dashboard.delete("sessions", params={"q": "kyoto"}, expected=2)
    assert dashboard.delete("sessions", params={"q": "kyoto"}, expected=1)["deleted"] == [first]


@pytest.mark.unit
def test_grouped_rows_do_not_delete_unseen_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    folder = tmp_path / "tools"
    folder.mkdir()
    for index in range(2):
        (folder / f"items-{index}.json").write_text(
            '{"endpoint":"https://example.org/query","parameters":["q","n' + str(index) + '"]}'
        )
    params = {"grouped": "1", "q": "items-0"}
    assert dashboard.page("tools", params)["matched"] == 1
    with pytest.raises(dashboard.StaleSelection):
        dashboard.delete("tools", params=params, expected=1)
    assert not dashboard.delete("tools", ids=["family/items"])["deleted"]
    assert dashboard.page("tools", {})["matched"] == 2
