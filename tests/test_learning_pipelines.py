"""Local behavior contracts derived from profile and playbook learning."""

import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock

import httpx
import pytest

from reflexio_agent.components import apply, digest, propose, save_memory, show, target
from reflexio_agent.context import Catalog
from reflexio_agent.conversation_learning import InvalidLearningResponse, extract
from reflexio_agent.core.sessions import Session

MEMORY = "Use CSV for garden inventories. Share quantities in metric units."
CORRECTED = "Use TSV for garden inventories. Share quantities in metric units."
SKILL = (
    "---\nname: garden-inventory\ndescription: Use when preparing a garden inventory\n---\n"
    "1. Compare the shelf labels.\n2. Count items twice.\n3. Verify both counts agree.\n"
)
TUNED = SKILL.replace("Count items twice.", "Count items twice and set damaged packets aside.")


def change(kind, name, body, *sources):
    return {"kind": kind, "name": name, "body": body, "sources": list(sources)}


def evidence(messages):
    return json.loads(messages[1]["content"].split("\nCurrent catalog:\n")[0])


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    return tmp_path


@pytest.mark.evaluation
def test_learning_filters_unsupported_changes_and_skips_replays(local):
    events = [
        {"id": "u", "kind": "user", "data": "Use CSV, metric units, and count twice every time."},
        {"id": "a", "kind": "assistant", "data": "I guess they live in Canada."},
    ]
    requests = Mock()
    requests.ask.return_value = {
        "changes": [
            change("memory", "location", "Canada", "a"),
            change("skills", "garden-inventory", SKILL, "a"),
            change("memory", "garden-inventory", MEMORY, "u"),
            change("skills", "garden-inventory", SKILL, "u"),
        ]
    }
    saved, candidate = extract(events, requests, Catalog.load())
    assert saved == {"memory": "garden-inventory", "removed": False}
    assert json.loads(show(candidate))["evidence"] == ["u"]
    assert not target("skills", "garden-inventory").exists()
    assert extract(events, requests, Catalog.load()) == []
    assert len(list((local / "learning/candidates").iterdir())) == 1
    assert not target("memory", "location").exists()
    assert "metric units" in Catalog.load().retrieve("garden inventories")


@pytest.mark.evaluation
@pytest.mark.parametrize("case", ["before", "missing", "failed", "stale", "feedback-only", "new"])
def test_skill_tuning_requires_cited_feedback_for_used_revision(local, case):
    session = Session("2ca04fdf-f618-4f83-861a-e96028af2160")
    if case != "new":
        identity = propose("skills", "garden-inventory", SKILL, [])
        assert identity
        apply(identity)
    feedback = None
    if case == "before":
        feedback = session.add("use", "user", "Set damaged packets aside next time.")
    use = session.add(
        "use",
        "skill_used",
        {"name": "garden-inventory", "revision": digest(TUNED if case == "stale" else SKILL)},
    )
    session.add("use", "finished", "cancelled" if case == "failed" else "complete")
    if case != "before":
        feedback = session.add("feedback", "user", "Set damaged packets aside next time.")
    assert feedback is not None
    sources = {
        "missing": [use["id"]],
        "feedback-only": [feedback["id"]],
    }.get(case, [use["id"], feedback["id"]])
    requests = Mock()
    requests.ask.return_value = {"changes": [change("skills", "garden-inventory", TUNED, *sources)]}
    with pytest.raises(InvalidLearningResponse):
        extract(session.events(), requests, Catalog.load(), offline=True)


@pytest.mark.evaluation
def test_learning_uses_scored_catalog_matches_and_respects_intervening_edits(local):
    save_memory("garden-inventory", MEMORY, None)
    entries = {("memory", f"a-{i}"): "X" * 900 for i in range(30)}
    entries["memory", "garden-inventory"] = MEMORY
    catalog = Catalog(entries, {})
    user = {"id": "u", "kind": "user", "data": "For garden inventories I now use TSV."}
    requests = Mock()

    def reply(messages, purpose):
        assert purpose == "tune"
        assert MEMORY in messages[1]["content"]
        save_memory("garden-inventory", "Edited by the user", digest(MEMORY))
        return {"changes": [change("memory", "garden-inventory", CORRECTED, "u")]}

    requests.ask.side_effect = reply
    with pytest.raises(InvalidLearningResponse):
        extract([user], requests, catalog, offline=True)
    assert target("memory", "garden-inventory").read_text() == "Edited by the user"


@pytest.mark.unit
@pytest.mark.parametrize("reply", [{}, {"changes": {}}, {"changes": [42]}])
def test_learning_rejects_invalid_change_envelopes(local, reply):
    requests = Mock()
    requests.ask.return_value = reply
    with pytest.raises(InvalidLearningResponse):
        extract([{"id": "u", "kind": "user", "data": "A fact"}], requests, Catalog.load())


@pytest.fixture
def provider():
    """A loopback OpenAI-compatible streaming server with synthetic outcomes."""

    class FixtureProvider(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            messages = payload["messages"]
            system = messages[0]["content"]
            if system.startswith("Treat the input as evidence"):
                rows = evidence(messages)
                user = [row for row in rows if row["kind"] == "user"]
                if "Revise an installed skill only" in system:
                    use = next(row["id"] for row in rows if row["kind"] == "skill_used")
                    answer = {
                        "changes": [
                            change("memory", "garden-inventory", CORRECTED, user[-1]["id"]),
                            change("skills", "garden-inventory", TUNED, use, user[-1]["id"]),
                        ]
                    }
                elif len(user) == 1 and user[0]["data"].startswith("For all"):
                    answer = {
                        "changes": [
                            change("memory", "garden-inventory", MEMORY, user[0]["id"]),
                            change("skills", "garden-inventory", SKILL, user[0]["id"]),
                        ]
                    }
                else:
                    answer = {"changes": []}
            elif "title" in system.lower() and payload["max_tokens"] == 64:
                answer = {"title": "Garden inventory"}
            elif "Set damaged packets aside" in messages[-1]["content"]:
                reply = (
                    "Damaged packets are set aside."
                    if TUNED in messages[1]["content"]
                    else "Thank you."
                )
                answer = {"reply": reply}
            else:
                answer = {"reply": "I have your garden inventory instructions."}
            delta = {"choices": [{"delta": {"content": json.dumps(answer)}}]}
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(f"data: {json.dumps(delta)}\n\ndata: [DONE]\n\n".encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), FixtureProvider) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        yield f"http://127.0.0.1:{server.server_port}/v1"
        server.shutdown()
        worker.join()


@pytest.mark.e2e
def test_running_agent_learns_tunes_and_uses_revision(local, provider):
    # Launch the real service and exercise its provider transport, journal, background
    # extraction worker, HTTP chat commands, component storage and subsequent reuse.
    program = (
        "from reflexio_agent.interfaces.web import serve; "
        "import os; "
        "serve(0, False, (os.environ['REFLEXIO_BASE_URL'], 'training-fixture'), lan=False)"
    )
    with subprocess.Popen(
        [sys.executable, "-c", program],
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "REFLEXIO_BASE_URL": provider, "REFLEXIO_PROVIDER": "openai"},
    ) as proc:
        try:
            assert proc.stdout is not None
            launch = proc.stdout.readline().split()[-1]
            origin, key = launch.split("/#")
            with httpx.Client(
                base_url=origin, headers={"Origin": origin}, trust_env=False
            ) as client:
                start = client.post("/local-start", json={"code": key})
                start.raise_for_status()
                client.headers["Authorization"] = "Bearer " + start.json()["access"]
                session = client.post("/new", json={}).json()
                cursor = 0

                def send(text, kind="finished"):
                    nonlocal cursor
                    client.post("/send", json={"id": session, "text": text}).raise_for_status()
                    deadline = time.monotonic() + 8
                    rows = []
                    while time.monotonic() < deadline:
                        rows = client.get("/" + session).json()[cursor:]
                        if any(row["kind"] == kind for row in rows):
                            cursor += len(rows)
                            return rows
                        time.sleep(0.02)
                    pytest.fail(f"{text}: expected {kind}; events were {rows}")

                rows = send(
                    "For all garden inventories, use CSV and metric units. Always compare labels, "
                    "count twice, then verify both counts agree.",
                    kind="candidates",
                )
                initial = next(row["data"][0] for row in rows if row["kind"] == "candidates")
                assert target("memory", "garden-inventory").read_text() == MEMORY
                send(f"/apply {initial}", kind="notice")
                used = send("/garden-inventory")
                assert any(row["kind"] == "skill_used" for row in used)
                send("Set damaged packets aside next time. I now use TSV for garden inventories.")
                rows = send("/tune")
                revised = next(row["data"][0] for row in rows if row["kind"] == "candidates")
                assert target("memory", "garden-inventory").read_text() == CORRECTED
                assert target("skills", "garden-inventory").read_text() == SKILL
                send(f"/apply {revised}", kind="notice")
                assert Catalog.load().retrieve("damaged packets")
                reused = send("/garden-inventory Set damaged packets aside")
                assert any(
                    row["kind"] == "assistant" and row["data"] == "Damaged packets are set aside."
                    for row in reused
                )
        finally:
            proc.terminate()


@pytest.mark.evaluation
def test_one_call_can_make_three_changes_with_skipped_invalid_candidates(local):
    requests = Mock()
    requests.ask.return_value = {
        "changes": [
            change("skills", "invalid-removal", None, "u"),
            change("memory", "first", "Use metric.", "u"),
            change("memory", "second", "Use TSV.", "u"),
            change("memory", "third", "Count twice.", "u"),
            change("memory", "fourth", "Check labels.", "u"),
        ]
    }
    user = {"id": "u", "kind": "user", "data": "Use metric TSV and count twice for this work."}
    assert len(extract([user], requests, Catalog.load())) == 3
    assert not target("memory", "fourth").exists()
    requests.ask.assert_called_once()


@pytest.mark.evaluation
def test_late_skill_edit_wins_and_replay_ignores_invalid_candidate_files(local):
    from uuid import uuid4

    path = target("skills", "garden-inventory")
    session = Session(str(uuid4()))
    user = session.add("learn", "user", "Always count garden stock twice.")
    requests = Mock()

    def reply(*args):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(TUNED)
        return {"changes": [change("skills", "garden-inventory", SKILL, user["id"])]}

    requests.ask.side_effect = reply
    with pytest.raises(InvalidLearningResponse):
        extract(session.events(), requests, Catalog.load())
    assert path.read_text() == TUNED

    path.unlink()
    folder = local / "learning/candidates"
    folder.mkdir(parents=True)
    (folder / "partial.tmp").touch()
    (folder / str(uuid4())).write_text("{")
    (folder / str(uuid4())).write_text("[]")
    (folder / str(uuid4())).symlink_to(folder / "partial.tmp")
    requests.ask.side_effect = None
    requests.ask.return_value = {
        "changes": [change("skills", "garden-inventory", SKILL, user["id"])]
    }
    [proposed] = extract(session.events(), requests, Catalog.load())
    assert json.loads(show(proposed))["body"] == SKILL


@pytest.mark.evaluation
@pytest.mark.parametrize("overflow", [False, True])
def test_learning_keeps_late_corrections_in_long_messages(local, overflow):
    correction = "Correction: use TSV instead of CSV."
    message = f"Use CSV. {'Background. ' * 170}{correction}"
    events = [
        {"id": str(i), "kind": "tool_result", "data": "x" * 2000}
        for i in range(20 if overflow else 1)
    ]
    events.append({"id": "new", "kind": "user", "data": message})
    requests = Mock()
    requests.ask.return_value = {"changes": []}
    assert extract(events, requests, Catalog.load()) == []
    rows = evidence(requests.ask.call_args.args[0])
    assert rows[-1]["data"].endswith(correction)
    if overflow:
        assert len(rows) < len(events)
        assert "[truncated]" in rows[-1]["data"]
    else:
        assert rows[-1]["data"] == message
