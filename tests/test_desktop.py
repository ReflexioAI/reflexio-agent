import hashlib
import plistlib
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest

from reflexio_agent.interfaces import desktop


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "darwin", reason="Requires macOS bundle signing")
def test_signed_mac_bundle_starts_notification_renderer(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.delenv("ELECTRON_RUN_AS_NODE", raising=False)
    executable = desktop.electron_runtime()
    subprocess.run(
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", executable.parents[2]],
        check=True,
        timeout=30,
    )
    smoke = tmp_path / "smoke.cjs"
    smoke.write_text("""
const {app, BrowserWindow, Notification} = require("electron");
app.whenReady().then(async () => {
  const win = new BrowserWindow({
    show: false,
    webPreferences: {sandbox: true, contextIsolation: true, preload: process.argv[2],
                     additionalArguments: ["--reflexio-notifications"]},
  });
  await win.loadURL("data:text/html,Reflexio");
  const bridge = await win.webContents.executeJavaScript(
    "typeof window.reflexioNotifications.show"
  );
  app.exit(bridge === "function" && Notification.isSupported() ? 0 : 1);
}).catch(error => { console.error(error); app.exit(1); });
""")
    preload = Path(desktop.__file__).with_name("desktop_preload.cjs")
    subprocess.run([executable, smoke, preload], check=True, timeout=45)


@pytest.mark.unit
def test_first_launch_verifies_download_and_reuses_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    monkeypatch.setattr(desktop.platform, "machine", lambda: "arm64")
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
            contents = binary.parents[1]
            (contents / "Resources").mkdir()
            (contents / "Info.plist").write_bytes(
                plistlib.dumps({"CFBundleExecutable": "Electron"})
            )
        elif args[0] == "/usr/bin/codesign":
            assert args[1:4] == ["--force", "--sign", "-"]
            bundle = Path(args[-1])
            assert bundle.name == "Reflexio Agent.app"
            metadata = plistlib.loads((bundle / "Contents/Info.plist").read_bytes())
            assert metadata["CFBundleIdentifier"] == "ai.reflexio.agent"
            assert metadata["CFBundleExecutable"] == "Electron"
            assert (bundle / "Contents/Resources/reflexio.icns").read_bytes().startswith(b"icns")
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
    assert len(commands) == 4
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


@pytest.mark.unit
def test_unavailable_desktop_runtime_reports_browser_alternative(monkeypatch):
    monkeypatch.setattr(desktop.platform, "machine", lambda: "unsupported")
    with pytest.raises(SystemExit, match="Desktop is unavailable"):
        desktop.open_window("http://127.0.0.1:8765/")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("error", "message"),
    [
        (OSError("launch failed"), "Could not start Reflexio Desktop"),
        (subprocess.CalledProcessError(1, ["/usr/bin/unzip"]), "Could not start Reflexio Desktop"),
    ],
)
def test_desktop_setup_failure_is_reported(monkeypatch, error, message):
    from unittest.mock import Mock

    monkeypatch.setattr(desktop, "electron_runtime", Mock(side_effect=error))
    with pytest.raises(SystemExit, match=message):
        desktop.open_window("http://127.0.0.1:8765/")
