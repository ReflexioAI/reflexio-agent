from unittest.mock import Mock

import pytest

from reflexio_agent.configuration import read_config, setup
from reflexio_agent.secrets import NoKeychain

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"action": "other"}, "Unknown connection"),
        ({"action": "activate", "account_id": "retired"}, "Unknown account"),
        ({"action": "add", "name": " "}, "Enter an account name"),
        ({"action": "add", "name": "system DEFAULT"}, "different account name"),
        ({"action": "activate"}, "Set up this connection"),
    ],
)
def test_invalid_account_changes_preserve_settings(tmp_path, monkeypatch, arguments, message):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(setup, "credential", lambda *args: "")
    with pytest.raises(ValueError, match=message):
        setup.configure("openai", **arguments)
    assert read_config() == {}


def test_unavailable_keychain_releases_new_account_name(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(setup, "credential", Mock(side_effect=NoKeychain("unavailable")))
    with pytest.raises(NoKeychain, match="unavailable"):
        setup.configure("openai", "add", "sample", name="Work")
    assert read_config()["accounts"]["openai"] == {}
    assert "selected_accounts" not in read_config()


@pytest.mark.parametrize(
    ("provider", "release_fails", "expected"),
    [
        ("openai", False, "disk full"),
        ("openai", True, "Remove the empty account"),
        ("chatgpt", False, "unconfirmed revocation"),
        ("chatgpt", True, "unconfirmed revocation"),
    ],
)
def test_rollback_after_credential_saved(tmp_path, monkeypatch, provider, release_fails, expected):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    stored = Mock(return_value="")
    login = Mock()
    logout = Mock(return_value="unconfirmed revocation")
    monkeypatch.setattr(setup, "credential", stored)
    monkeypatch.setattr(setup.chatgpt, "login", login)
    monkeypatch.setattr(setup.chatgpt, "logout", logout)
    write = setup.write_config

    def fail_at_activation(config):
        if "selected_accounts" in config or (release_fails and not config["accounts"][provider]):
            raise OSError("disk full")
        write(config)

    monkeypatch.setattr(setup, "write_config", fail_at_activation)
    with pytest.raises((OSError, ValueError), match=expected):
        setup.configure(provider, "add", "sample", name="Work")
    if provider == "chatgpt":
        logout.assert_called_once_with(login.call_args.args[0], forget=True)
    else:
        _, saved, _ = stored.call_args_list[0].args
        stored.assert_called_with("delete", saved)
    config = read_config()
    assert "selected_accounts" not in config
    assert list(config["accounts"][provider].values()) == (["Work"] if release_fails else [])


def test_failed_atomic_write_preserves_original(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    setup.write_config({"model": "old"})
    monkeypatch.setattr(setup.os, "replace", Mock(side_effect=OSError("read only")))
    with pytest.raises(OSError, match="read only"):
        setup.write_config({"model": "new"})
    assert read_config() == {"model": "old"}
    assert {p.name for p in tmp_path.iterdir()} == {"config.yaml", ".internal"}
