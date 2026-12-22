import hashlib
import plistlib
import runpy
import shutil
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
    bundle = executable.parents[2]
    location = Path(str(bundle.parent) + ".node")
    subprocess.run(
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", bundle],
        check=True,
        timeout=30,
    )
    # Launch Services can keep an exited foreground app in the Dock while its
    # process coalition is still alive. Give the hidden smoke test its own identity.
    smoke_bundle = tmp_path / "Reflexio Desktop Smoke Test.app"
    if bundle.is_relative_to(tmp_path):
        bundle.rename(smoke_bundle)
    else:
        shutil.copytree(bundle, smoke_bundle, symlinks=True)
    bundle = smoke_bundle
    executable = bundle / "Contents/MacOS/Electron"
    shutil.copy2(location, bundle / "Contents/Resources/location.node")
    installer = runpy.run_path(str(Path(__file__).parents[1] / "packaging/macos/installer.py"))
    addon = bundle / "Contents/Resources/app/installer.node"
    addon.parent.mkdir(exist_ok=True)
    assert not installer["prepare"](bundle, "unknown")
    assert not addon.exists()
    assert installer["prepare"](bundle, desktop.VERSION)
    info = bundle / "Contents/Info.plist"
    metadata = plistlib.loads(info.read_bytes())
    metadata.update(
        CFBundleIdentifier="ai.reflexio.agent.smoke-test",
        CFBundleName="Reflexio Desktop Smoke Test",
        CFBundleDisplayName="Reflexio Desktop Smoke Test",
        LSUIElement=True,
    )
    info.write_bytes(plistlib.dumps(metadata))
    subprocess.run(
        ["/usr/bin/codesign", "--force", "--sign", "-", bundle],
        check=True,
        timeout=30,
    )
    smoke = tmp_path / "smoke.cjs"
    smoke.write_text("""
const {app, BrowserWindow, Notification} = require("electron");
app.whenReady().then(async () => {
  require(process.argv[3]);
  const location = require(process.resourcesPath + "/location.node");
  if (typeof location.start !== "function" || location.read() !== undefined) app.exit(1);
  location.cancel();
  const win = new BrowserWindow({
    show: false,
    webPreferences: {sandbox: true, contextIsolation: true, preload: process.argv[2],
                     additionalArguments: ["--reflexio-notifications", "--reflexio-privacy"]},
  });
  await win.loadURL("data:text/html,Reflexio");
  const bridge = await win.webContents.executeJavaScript(
    "typeof window.reflexioNotifications.show + typeof window.reflexioPrivacy.requestMicrophone " +
    "+ typeof window.reflexioRegion"
  );
  const ready = Notification.isSupported() && !app.dock.isVisible();
  const region = app.getLocaleCountryCode();
  app.exit(bridge === "functionfunctionfunction" && ready && typeof region === "string" ? 0 : 1);
}).catch(error => { console.error(error); app.exit(1); });
""")
    preload = Path(desktop.__file__).with_name("desktop_preload.cjs")
    result = subprocess.run(
        [executable, smoke, preload, addon], check=True, timeout=45, stderr=subprocess.PIPE
    )
    assert b"using standard installer scheduling" not in result.stderr


@pytest.mark.unit
def test_first_launch_verifies_download_and_reuses_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(desktop.sys, "platform", "darwin")

    def sdk_missing(resources):
        raise FileNotFoundError

    monkeypatch.setattr(desktop.mac_location, "prepare", sdk_missing)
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
            assert metadata["NSLocationUsageDescription"]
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
    monkeypatch.setattr(
        desktop.mac_location, "prepare", lambda root: (root / "location.node").touch()
    )
    desktop.open_window("private-url")
    assert Path(str(desktop.electron_runtime().parents[3]) + ".node").exists()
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


@pytest.mark.unit
def test_unsupported_platform_points_to_the_service(monkeypatch):
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    monkeypatch.setattr(desktop.platform, "machine", lambda: "AMD64")
    with pytest.raises(SystemExit, match="unavailable on win32-amd64.*service start"):
        desktop.open_window("private-url")


@pytest.mark.unit
def test_linux_download_without_executable_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(desktop.sys, "platform", "linux")
    monkeypatch.setattr(desktop.platform, "machine", lambda: "aarch64")
    payload = b"archive"
    monkeypatch.setitem(desktop.DIGESTS, "linux-arm64", hashlib.sha256(payload).hexdigest())

    @contextmanager
    def download(method, url, **kwargs):
        yield httpx.Response(200, request=httpx.Request(method, url), content=payload)

    commands = []

    def run(args, **kwargs):
        commands.append(args[0])
        (Path(args[-1]) / "electron").write_text("not executable")

    monkeypatch.setattr(desktop.httpx, "stream", download)
    monkeypatch.setattr(desktop.subprocess, "run", run)
    with pytest.raises(SystemExit, match="missing the application executable"):
        desktop.open_window("private-url")
    assert commands == ["unzip"]
    assert not any((tmp_path / ".internal/runtimes").glob("electron-*-linux-arm64"))


@pytest.mark.unit
def test_renderer_failure_outside_linux_does_not_fall_back(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    monkeypatch.setattr(desktop, "electron_runtime", lambda: tmp_path / "Electron")

    def fail(args, **kwargs):
        raise desktop.subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(desktop.subprocess, "run", fail)
    monkeypatch.setattr(desktop.webbrowser, "open", lambda uri: pytest.fail("browser"))
    with pytest.raises(SystemExit, match="Could not start Reflexio Desktop. Try"):
        desktop.open_window("private-url")


@pytest.mark.unit
def test_failed_runtime_download_reports_the_error_type(tmp_path, monkeypatch):
    def offline():
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(desktop, "electron_runtime", offline)
    with pytest.raises(SystemExit, match=r"\(ConnectError\). Try again"):
        desktop.open_window("private-url")


@pytest.mark.unit
def test_linux_fallback_prints_link_when_no_browser_opens(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(desktop.Path, "home", lambda: tmp_path)
    binary = tmp_path / "electron"
    monkeypatch.setattr(desktop.sys, "platform", "linux")
    monkeypatch.setattr(desktop, "electron_runtime", lambda: binary)

    def fail(args, **kwargs):
        raise desktop.subprocess.CalledProcessError(1, args)

    def interrupt(self):
        raise KeyboardInterrupt

    monkeypatch.setattr(desktop.subprocess, "run", fail)
    monkeypatch.setattr(desktop.webbrowser, "open", lambda uri: False)
    monkeypatch.setattr(desktop.threading.Event, "wait", interrupt)
    desktop.open_window("http://127.0.0.1:1234/#private")
    assert "Open this private link to connect: http://127.0.0.1:1234/#private" in (
        capsys.readouterr().err
    )
    assert not any(tmp_path.glob("Reflexio-*"))


@pytest.mark.unit
def test_mac_location_builds_in_process_module(tmp_path, monkeypatch):
    def run(args, **kwargs):
        assert args[:3] == ["/usr/bin/xcrun", "clang", "-fobjc-arc"]
        assert "CoreLocation" in args
        assert args[-3].name == "mac_location.m"
        assert args[-1] == tmp_path / "location.node"
        assert kwargs["check"]

    monkeypatch.setattr(desktop.subprocess, "run", run)
    desktop.mac_location.prepare(tmp_path)
