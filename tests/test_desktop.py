import hashlib
from contextlib import contextmanager

import httpx
import pytest

from reflexio_agent.interfaces import desktop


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
