import json
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest

from reflexio_agent.context.budget import Budget, cost
from reflexio_agent.context.builder import Background, Builder
from reflexio_agent.context.compact import History, Results
from reflexio_agent.context.related import related
from reflexio_agent.core.documents import document_section
from reflexio_agent.core.sessions import Session, change_session

pytestmark = pytest.mark.unit


def event(i, text, kind="user"):
    return {"run": str(i), "id": str(uuid4()), "data": text, "kind": kind}


def build(
    rows=(), window=8192, document="", knowledge="", task="Japan hotel budget"
) -> tuple[Builder, list[dict]]:
    source = Background(
        History(list(rows), task), knowledge, "skills/travel: Plan trips", "", document, ""
    )
    return Builder({"context_window": window}, source), [
        {"role": "system", "content": "Always ask before booking."},
        {"role": "user", "content": "Rules"},
        {"role": "user", "content": task},
    ]


def observe(builder, messages, text, tool="shell"):
    messages.append({"role": "assistant", "content": json.dumps({"tool": tool, "args": {}})})
    builder.indices.append(len(messages))
    messages.append({"role": "user", "content": "Tool observation: " + text})


def test_minimum_window_can_answer_with_local_cli_capabilities(tmp_path, monkeypatch):
    from reflexio_agent.core import engine
    from reflexio_agent.core.capabilities import Capabilities

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    (tmp_path / "notes").mkdir()
    (tmp_path / "config.yaml").write_text(f"vault_path: {tmp_path / 'notes'}\n")
    chat = Session(str(uuid4()))
    chat.set_title("test")

    def ask(self, messages, purpose):
        assert purpose == "chat"
        assert messages[-1]["content"] == "Hi"
        self.left -= 1
        return {"reply": "Hello"}

    monkeypatch.setattr(engine.Requests, "ask", ask)
    engine.run(
        chat,
        "Hi",
        secret="placeholder",
        config=engine.settings({"calls": 1, "context_window": 4096}),
        capabilities=Capabilities(
            local_results=True, vault_access=True, chat_recall=True, manage_tools=True
        ),
    )
    assert chat.events()[-1]["data"] == "complete"
    assert any(e["kind"] == "assistant" and e["data"] == "Hello" for e in chat.events())


def test_budget():
    assert Budget.resolve({"model": "llama3.2"}).window == 8192
    assert (
        Budget.resolve(
            {"provider": "openai", "model": "gpt-4o", "base_url": "https://api.openai.com/v1"}
        ).window
        == 128000
    )
    assert (
        Budget.resolve(
            {
                "provider": "anthropic",
                "model": "claude-sonnet-4-6",
                "base_url": "https://api.anthropic.com/v1",
            }
        ).window
        == 200000
    )
    assert Budget.resolve({}).window == 32768
    with pytest.raises(ValueError):
        Budget.resolve({"context_window": True})
    assert Budget(4096).output == 614
    assert Budget(32768).allocate(
        70, dict(recent=100, knowledge=100, observations=0, working=0)
    ) == dict(recent=43, knowledge=27, observations=0, working=0)


@pytest.mark.parametrize("letter", ["旅", "a"])
def test_whole_turns(letter):
    rows = [event(0, "Japan budget $180"), event(0, "ok", "assistant"), event(1, letter * 2200)]
    b, m = build(rows)
    payload, report = b.build(m)
    assert not report["compacted_turns"]
    text = payload[1]["content"].split("Conversation history: ")[1]
    assert json.loads(text) == [
        ["user", "Japan budget $180"],
        ["assistant", "ok"],
        ["user", letter * 2200],
    ]
    assert letter * 2200 in text


def test_compaction_rebuilds_sources_and_keeps_corrections():
    rows = [
        event(0, "Japan hotel budget $180"),
        event(0, "Actually $250", "direction"),
        event(0, "Maybe $500?", "assistant"),
        event(1, document_section("file", "not authored")),
    ]
    rows.extend(event(n, "work " * 80) for n in range(2, 100))
    b, m = build(rows, knowledge="memory/trip: prefer rail\n" + "long" * 10000)
    payload, report = b.build(m)
    text = payload[1]["content"]
    assert report["compacted_turns"] > 50 and report["pressure"] > 95
    assert "$180" in text and "correction" in text and "$250" in text
    assert "not authored" not in text
    assert rows[1]["id"] in report["checkpoint"]
    assert report["catalog"] == ["memory/trip"]
    assert "prefer rail" not in str(report)
    assert json.loads(text.split("Conversation history: ")[1])[-1] == ["user", "work " * 80]
    assert b.build(m)[0] == payload
    larger, msg = build(rows, window=128000)
    assert not larger.build(msg)[1]["compacted_turns"]
    fresh, inp = build(rows[4:])
    assert "$250" not in str(fresh.build(inp))


def test_huge_document_and_invalid_page():
    doc = document_section("doc", "text" * 12000)
    b, m = build(document="past" * 20000, task="Read" + doc)
    payload, report = b.build(m)
    assert "Read\n\n[Attached file ref=file6" in payload[2]["content"]
    assert "document" in report["offloaded"]
    assert b.results.read({"ref": "file6", "offset": 100, "limit": 3})["text"] == doc[102:105]
    assert "error" in Results().read({"ref": "file6"})
    assert "error" in b.results.read({"ref": "file6", "offset": -1})
    assert "error" in b.results.read({"ref": "file6", "limit": 3001})
    m[2]["content"] = "text" * 12000
    with pytest.raises(ValueError, match="context window"):
        b.build(m)


def test_small_window_preserves_saved_plan_and_browser_text():
    b, m = build(window=4096)
    m[0]["content"] += "x" * 5500
    observe(b, m, "Booked departure at 6 PM", "vault")
    observe(b, m, "Flight status unknown", "browser")
    m[-1]["content"] = [{"type": "text", "text": m[-1]["content"]}, {"type": "image_url"}]
    payload, report = b.build(m)
    assert "Booked departure" in payload[-3]["content"]
    assert "Flight status unknown" in payload[-1]["content"]
    assert "image omitted" in payload[-1]["content"]
    assert report["estimated"] <= b.budget.available
    # Do not drop the required screenshot of a native app or modify the original observation.
    assert m[-1]["content"][1]["type"] == "image_url"
    m[-2]["content"] = '{"tool":"computer","args":{}}'
    with pytest.raises(ValueError, match="context window"):
        b.build(m)


def test_50_observations_with_steering_and_image():
    b, m = build()
    for i in range(50):
        observe(b, m, str(i) + "x" * 5000)
    m[-1]["content"] = [{"type": "text", "text": m[-1]["content"]}, {"type": "image_url"}]
    m.append({"role": "user", "content": "Use Lyon instead."})
    payload, report = b.build(m)
    assert len(report["offloaded"]) == 50
    assert b.results.read({"ref": "r4"})["text"].startswith("0x")
    assert payload[-2]["content"][1]["type"] == "image_url"
    assert payload[-1] == m[-1]
    assert report["estimated"] == sum(map(cost, payload)) <= b.budget.available
    assert "Already attempted" in payload[1]["content"]
    assert payload[0] == m[0] and payload[2] == m[2]


def test_pressure_and_deduplication():
    for chars, pressure in [(3000, False), (6300, True)]:
        b, m = build()
        observe(b, m, "x" * chars)
        observe(b, m, "x" * chars)
        payload, report = b.build(m)
        assert (report["pressure"] >= 60) == pressure
        assert bool(report["offloaded"]) == pressure
        assert (len(payload) < len(m)) == pressure
    b, m = build()
    observe(b, m, "y" * 16000)
    payload, report = b.build(m)
    assert 75 <= report["pressure"] < 85 and "preview" in str(payload)
    observe(b, m, "result page", "read_result")
    assert b.build(m)[0][-1] == m[-1]


def test_overflow_retry_once_only_for_smaller_prompt():
    requests = Mock(left=2, config={"context_diagnostics": True})
    error = httpx.HTTPStatusError(
        "too big",
        request=httpx.Request("POST", "https://example.org"),
        response=httpx.Response(400, text="context_length_exceeded"),
    )
    requests.ask.side_effect = [error, {"reply": "ok"}]
    b, m = build([event(i, "x" * 900) for i in range(50)])
    assert b.ask(requests, m) == {"reply": "ok"}
    first, second = [c.args[0] for c in requests.ask.call_args_list]
    assert sum(map(cost, second)) < sum(map(cost, first))
    assert requests.event.call_args.args[1]["retry"]
    requests.ask.side_effect = error
    with pytest.raises(ValueError, match="context_window"):
        b.ask(requests, m)
    assert requests.ask.call_count == 4
    b, m = build()
    # An installed resource now fits even when it is the only optional line.
    assert b.build(m)[1]["discovery"] == ["skills/travel"]
    b.source.resources = ""  # A genuinely minimal request has nothing left to drop.
    with pytest.raises(ValueError, match="context_window"):
        b.ask(requests, m)
    requests.left = 0
    with pytest.raises(ValueError, match="context_window"):
        b.ask(requests, m)
    assert requests.ask.call_count == 6
    error.response = httpx.Response(400, text="bad parameter")
    with pytest.raises(httpx.HTTPStatusError):
        b.ask(requests, m)


def test_scope_and_deletion(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    a, b = (Session(str(uuid4())) for _ in range(2))
    for s, city in [(a, "Tokyo"), (b, "Kyoto")]:
        s.add("r", "started", {})
        s.add("r", "user", "Japan hotel in " + city)
        s.add("r", "finished", "complete")
    assert len(related(a, "Japan hotel", "all")) == 2
    assert related(a, "Japan hotel", "current")[0]["session"] == a.id
    assert related(a, "Japan hotel", "other")[0]["session"] == b.id
    with pytest.raises(ValueError):
        related(a, "Japan", "unknown")
    change_session(b.id, "delete")
    assert len(related(a, "Japan hotel", "all")) == 1


@pytest.mark.integration
def test_agent_pages_result_without_replaying_or_logging_page(tmp_path, monkeypatch):
    from reflexio_agent.core import engine

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    chat = Session(str(uuid4()))
    chat.set_title("test")
    calls = []

    def ask(self, messages, purpose, **kwargs):
        assert purpose == "chat"
        self.left -= 1
        calls.append(messages)
        if len(calls) == 1:
            return {"tool": "shell", "args": {"script": "test"}}
        if len(calls) == 2:
            assert "private-page" not in str(messages)
            return {"tool": "read_result", "args": {"ref": "r4", "offset": 3000, "limit": 50}}
        assert "private-page" in str(messages[-1])
        return {"reply": "done"}

    dispatch = Mock(return_value={"output": "x" * 3000 + "private-page" + "y" * 16000})
    monkeypatch.setattr(engine.Requests, "ask", ask)
    monkeypatch.setattr(engine.Environment, "execute", dispatch)
    engine.run(
        chat,
        "Look up data",
        secret="placeholder",
        config=engine.settings({"calls": 3, "context_window": 8192, "context_diagnostics": True}),
    )
    assert chat.events()[-1]["data"] == "complete"
    assert len(calls) == 3 and dispatch.call_count == 1
    assert "private-page" not in chat.log.read_text()
    assert any(
        e["kind"] == "context" and e["data"].get("page_characters") == 50 for e in chat.events()
    )
    assert calls[0][0] == calls[2][0]


def test_dependency_handoff_is_local_and_recoverable():
    source = Background.assignment("Check the price", {"research": "文" * 6000 + "evidence"})
    child = Builder({"context_window": 8192}, source)
    parent, m = build([event(1, "private parent history")])
    child_payload, report = child.build(m)
    assert "private parent history" not in str(child_payload)
    assert "document" in report["offloaded"]
    raw = child.results.items["document"]
    assert "evidence" in child.results.read({"ref": "document", "offset": len(raw) - 16})["text"]
    assert "error" in parent.results.read({"ref": "document"})
    assert "evidence" not in str(parent.build(m))


def test_pressure_releases_large_source_and_preserves_instruction_error():
    b, m = build([event(i, "abc" * 500) for i in range(50)], document="a" * 8800)
    _, report = b.build(m)
    assert "document" in report["offloaded"]
    m[2]["content"] = "a" * ((b.budget.available - 45) * 3)
    observe(b, m, "a" * 14000)
    with pytest.raises(ValueError, match="after compaction"):
        b.build(m)


def test_recent_update_is_visible_next_to_older_checkpoint():
    rows = [event(0, "Japan hotel budget $180")]
    rows.extend(event(i, "old work notes " * 50) for i in range(1, 100))
    rows.extend([event(100, "Japan hotel budget is now $250"), event(101, "Japan hotel budget?")])
    b, m = build(rows)
    payload, report = b.build(m)
    context = payload[1]["content"]
    assert report["compacted_turns"] and rows[0]["id"] in report["checkpoint"]
    assert 'Most recent matching user statement: "Japan hotel budget is now $250"' in context
    assert context.count("$250") == 2
    assert "Japan hotel budget?" in context


def test_no_checkpoint_revives_an_instruction_without_its_correction():
    history = History(
        [event(0, "Book Tokyo"), event(0, "Cancel that. " + "x" * 1500, "direction")], "Book Tokyo"
    )
    assert not history.render(0, 90)[0]
    assert not history.latest(0, 90)


def test_distinct_actions_with_identical_results_are_recoverable():
    b, m = build()
    for command in ("first", "second", "third"):
        observe(b, m, "same" * 4000)
        m[-2]["content"] = json.dumps({"tool": "shell", "args": {"script": command}})
    payload, _ = b.build(m)
    assert '["shell", "a4", "r8"]' in payload[1]["content"]
    assert '["shell", "a6", "r8"]' in payload[1]["content"]
    assert json.loads(payload[-2]["content"])["action_ref"] == "a8"
    for i in (4, 6, 8):
        assert b.results.read({"ref": f"a{i}"})["text"] == m[i - 1]["content"]
    assert "error" in Results().read({"ref": "a4"})


def test_image_and_large_document_keep_both_sources():
    b, m = build()
    image = {"type": "image_url", "image_url": {"url": "example"}}
    m[2]["content"] = [
        {"type": "text", "text": "Read" + document_section("doc", "x" * 8500 + "CEDAR")},
        {"type": "text", "text": "Image label"},
        image,
    ]
    payload, report = b.build(m)
    parts = payload[2]["content"]
    assert parts[1:] == m[2]["content"][1:]
    assert parts[0]["text"].startswith("Read\n\n[Attached file ref=file0-6")
    assert "CEDAR" in b.results.read({"ref": "file0-6", "offset": 8400})["text"]
    assert 2048 < report["estimated"] <= b.budget.available


@pytest.mark.parametrize(("used", "count"), [(10079, 1), (13200, 0), (3000, 4)])
def test_shared_views_fit_after_current_image_and_task(used, count):
    builder, messages = build(window=16384)
    observe(builder, messages, "Click delivered. Inspect the result.")

    def view(name):
        return [
            {"type": "text", "text": name},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
        ]

    messages.append({"role": "user", "content": view("current")})
    _, initial = builder.build(messages)
    messages[0]["content"] += "a" * 3 * (used - initial["estimated"])
    requests = Mock(config={"context_diagnostics": True})
    previous = [view(str(i)) for i in range(4)]
    builder.ask(requests, messages, earlier_views=previous)
    payload = requests.ask.call_args.args[0]
    expected = [str(i) for i in range(4 - count, 4)] + ["current"]
    assert [item["text"] for item in payload[-1]["content"][::2]] == expected
    assert (
        sum(map(cost, payload))
        == requests.event.call_args.args[1]["estimated"]
        <= builder.budget.available
    )
    assert messages[-1]["content"] == view("current")
