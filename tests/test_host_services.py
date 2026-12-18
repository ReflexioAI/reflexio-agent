from contextlib import nullcontext
from ipaddress import IPv4Network
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from reflexio_agent import secrets
from reflexio_agent.interfaces import dictation, discovery, web

pytestmark = pytest.mark.unit


def test_transcription_normalizes_pcm_and_caches_model(monkeypatch, tmp_path):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    dictation.configure({"model": "base"})
    download = Mock(return_value="model.bin")
    model = Mock()
    model.transcribe.return_value = [
        SimpleNamespace(text=" A "),
        SimpleNamespace(text=" sentence."),
    ]
    factory = Mock(return_value=model)
    monkeypatch.setattr(dictation, "hf_hub_download", download)
    monkeypatch.setattr(dictation, "Model", factory)
    dictation._model.cache_clear()
    try:
        assert dictation.transcribe(bytes(8)) == ""
        download.assert_not_called()
        pcm = np.array([-16384, 8192], dtype="<i2").tobytes()
        monkeypatch.setattr(dictation, "speech", lambda *_: True)
        for _ in range(2):
            assert dictation.transcribe(pcm) == "A sentence."
        np.testing.assert_array_equal(model.transcribe.call_args.args[0], [-0.5, 0.25])
        download.assert_called_once()
        factory.assert_called_once()
        assert dictation.transcribe(pcm, live=True) == "A sentence."
        assert factory.call_args.kwargs["context_params"] == {"use_gpu": False}
        with dictation._lock, pytest.raises(BlockingIOError):
            dictation.transcribe(pcm, preview=True)
        for invalid in [b"", b"x", bytes(dictation.MAX_BYTES + 2)]:
            with pytest.raises(ValueError, match="Invalid audio"):
                dictation.transcribe(invalid)
    finally:
        dictation._model.cache_clear()


def test_discovery_lists_only_available_private_addresses(monkeypatch):
    mdns = Mock()
    info = Mock(port=8765)
    info.parsed_addresses.return_value = ["10.0.1.2", "127.0.0.1", "8.8.8.8", "0.0.0.0"]
    mdns.get_service_info.side_effect = [info, None]
    browser = Mock()

    def browse(zc, kind, listener):
        listener.add_service(zc, kind, "Office." + kind)
        listener.update_service(zc, kind, "Offline." + kind)
        listener.add_service(zc, kind, "Removed." + kind)
        listener.remove_service(zc, kind, "Removed." + kind)
        return browser

    monkeypatch.setattr(discovery, "Zeroconf", lambda **kwargs: nullcontext(mdns))
    monkeypatch.setattr(discovery, "ServiceBrowser", browse)
    monkeypatch.setattr(discovery.time, "sleep", lambda seconds: None)
    assert discovery.find_agents() == [{"name": "Office", "url": "http://10.0.1.2:8765"}]
    browser.cancel.assert_called_once()


def test_lan_listeners_require_private_ipv4(monkeypatch):
    import ifaddr

    def adapter(ip):
        return SimpleNamespace(ips=[SimpleNamespace(ip=ip, network_prefix=24)])

    monkeypatch.setattr(
        ifaddr,
        "get_adapters",
        lambda: [adapter("192.168.3.7"), adapter("127.0.0.1"), adapter(("::1", 0, 0))],
    )
    assert web.lan_interfaces() == {"192.168.3.7": IPv4Network("192.168.3.0/24")}
    monkeypatch.setattr(ifaddr, "get_adapters", lambda: [])
    with pytest.raises(SystemExit, match="private IPv4"):
        web.serve(0, True, "", lan=True)


def test_credential_lifecycle_uses_native_backend(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    backend = Mock()
    monkeypatch.setattr(secrets, "_NATIVE", {type(backend).__module__})
    monkeypatch.setattr(
        secrets.keyring, "get_keyring", lambda: SimpleNamespace(backends=[object(), backend])
    )
    with pytest.raises(ValueError, match="nonempty"):
        secrets.credential("set", "work")
    secrets.credential("set", "work", "fixture")
    backend.set_password.assert_called_once_with("reflexio-agent", "work", "fixture")
    assert (tmp_path / ".internal/state/credentials.changed").exists()
    backend.get_password.return_value = "fixture"
    assert secrets.credential("get", "work") == "fixture"
    secrets.credential("delete", "work")
    backend.delete_password.assert_called_once_with("reflexio-agent", "work")
