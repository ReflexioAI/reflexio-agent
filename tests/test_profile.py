from uuid import uuid4

import pytest

from reflexio_agent.configuration.profile import read_profile, update_profile
from reflexio_agent.core.engine import run
from reflexio_agent.core.sessions import Session
from reflexio_agent.models import Requests


@pytest.mark.integration
@pytest.mark.evaluation
def test_chat_uses_current_profile_on_each_turn(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    contexts = []

    def ask(self, messages, purpose):
        if purpose == "chat":
            contexts.append(messages[1]["content"])
            return {"reply": "Hi"}
        return {"changes": []}

    monkeypatch.setattr(Requests, "ask", ask)
    session = Session(str(uuid4()))
    update_profile(
        {
            "name": "Sam",
            "about": "Brief replies please",
            "email": "sam@example.org",
            "home_address": "1 Home Road",
            "work_address": "2 Work Lane",
        }
    )
    run(session, "Hello", demo=True)
    assert "Sam" in contexts[-1] and "Brief replies please" in contexts[-1]
    assert "sam@example.org" not in contexts[-1]
    assert "1 Home Road" not in contexts[-1] and "2 Work Lane" not in contexts[-1]
    update_profile({"name": "", "about": ""})
    run(session, "Hi again", demo=True)
    assert "User-provided profile" not in contexts[-1]


@pytest.mark.integration
def test_existing_profile_accepts_independent_address_updates(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    (tmp_path / "profile.json").write_text('{"name":"Sam","email":"","about":"","avatar":""}')
    assert read_profile()["home_address"] == read_profile()["work_address"] == ""
    update_profile({"home_address": " 1 Home Road\nUnit 2 ", "work_address": "2 Work Lane"})
    assert read_profile()["home_address"] == "1 Home Road\nUnit 2"
    update_profile({"home_address": ""})
    profile = read_profile()
    assert profile["home_address"] == ""
    assert profile["work_address"] == "2 Work Lane"
    assert profile["name"] == "Sam"
    with pytest.raises(ValueError):
        update_profile({"work_address": "x" * 501})
