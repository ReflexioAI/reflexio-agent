import hashlib
from contextlib import contextmanager

import httpx
import pytest

from reflexio_agent.interfaces import desktop


@pytest.mark.unit
def test_first_launch_verifies_download_and_reuses_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    monkeypatch.setattr(desktop.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(desktop, "__file__", str(tmp_path / "repo/src/pkg/interfaces/desktop.py"))
    payload = b"fixture"
    downloads = []
    commands = []

    @contextmanager
    def download(method, url, **kwargs):
        downloads.append(url)
        yield httpx.Response(200, request=httpx.Request(method, url), content=payload)

    def run(args, **kwargs):
        commands.append(args)
        if args[0] == "/usr/bin/ditto":
            binary = desktop.Path(args[-1]) / "Electron.app/Contents/MacOS/Electron"
            binary.parent.mkdir(parents=True)
            binary.touch(mode=0o700)
        else:
            assert kwargs["input"] == "private-url"
            assert "private-url" not in args
            assert args[0].name == "Electron"

    monkeypatch.setattr(desktop.httpx, "stream", download)
    monkeypatch.setattr(desktop.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="verified"):
        desktop.electron_runtime()
    assert commands == []

    monkeypatch.setitem(desktop.DIGESTS, "darwin-arm64", hashlib.sha256(payload).hexdigest())
    desktop.open_window("private-url")
    desktop.open_window("private-url")
    assert len(downloads) == 2
    assert len(commands) == 3
    assert "darwin-arm64.zip" in downloads[-1]


@pytest.mark.unit
def test_linux_sandbox_failure_uses_system_browser(tmp_path, monkeypatch):
    from urllib.parse import urlsplit

    monkeypatch.setattr(desktop.Path, "home", lambda: tmp_path)
    binary = tmp_path / "electron"
    private = "http://127.0.0.1:1234/#private"
    monkeypatch.setattr(desktop.sys, "platform", "linux")
    monkeypatch.setattr(desktop, "electron_runtime", lambda: binary)

    def fail(args, **kwargs):
        assert kwargs["input"] == private
        assert "--no-sandbox" not in args
        raise desktop.subprocess.CalledProcessError(1, args)

    opened = []

    def open_browser(uri):
        assert private not in uri
        path = desktop.Path(urlsplit(uri).path)
        assert path.parent.parent == tmp_path
        assert not path.parent.name.startswith(".")
        assert path.parent.stat().st_mode & 0o077 == 0
        assert private in path.read_text()
        opened.append(path)
        return True

    monkeypatch.setattr(desktop.subprocess, "run", fail)
    monkeypatch.setattr(desktop.webbrowser, "open", open_browser)
    monkeypatch.setattr(desktop.threading.Event, "wait", lambda self: None)
    desktop.open_window(private)
    assert len(opened) == 1 and not opened[0].exists()
