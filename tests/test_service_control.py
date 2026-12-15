import httpx
import pytest
from filelock import FileLock

from reflexio_agent.interfaces import service

KEY = "k" * 43
OLD = "http://127.0.0.1:4100/#" + KEY
NEW = "http://127.0.0.1:4200/#" + KEY

pytestmark = pytest.mark.unit


@pytest.fixture
def local_service(tmp_path, monkeypatch):
    """A recorded service whose HTTP replies, launch record and clock the test controls."""
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    state = {"links": [OLD], "reply": httpx.Response(202), "unverified": set(), "requests": []}
    clock = {"now": 0.0}

    def read_link(name):
        assert name == "service.url"
        return state["links"].pop(0) if len(state["links"]) > 1 else state["links"][0]

    def verify_link(url, local=False):
        assert local
        if url in state["unverified"]:
            state["unverified"].discard(url)
            raise ValueError("Not ready yet.")
        return url

    def reply(request):
        state["requests"].append(request)
        if isinstance(state["reply"], Exception):
            raise state["reply"]
        return state["reply"]

    real_client = httpx.Client
    monkeypatch.setattr(service, "read_link", read_link)
    monkeypatch.setattr(service, "verify_link", verify_link)
    monkeypatch.setattr(
        service.httpx,
        "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(reply), **kwargs),
    )

    def sleep(seconds):
        clock["now"] += seconds
        for hook in state.get("on_sleep", []):
            hook()

    monkeypatch.setattr(service.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(service.time, "sleep", sleep)
    state["clock"] = clock
    return state


def test_restart_waits_until_the_new_service_answers(local_service, capsys):
    # The new record appears before the new service can prove it holds the key.
    local_service["links"] = [OLD, NEW]
    local_service["unverified"] = {NEW}
    service.control("restart")
    assert capsys.readouterr().out == "Reflexio service restarted.\n"
    assert local_service["clock"]["now"] > 0


def test_stop_waits_until_the_service_releases_its_lock(local_service, tmp_path, capsys):
    local_service["links"] = [OLD, ""]
    held = FileLock(str(tmp_path / ".internal/locks/service.lock"))
    held.acquire()
    local_service["on_sleep"] = [held.release]
    service.control("stop")
    assert capsys.readouterr().out == "Reflexio service stopped.\n"
    assert local_service["clock"]["now"] > 0
