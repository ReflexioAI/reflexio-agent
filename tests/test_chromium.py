import subprocess
import sys

import pytest

from reflexio_agent.tools.chromium import ensure_chromium


@pytest.mark.unit
def test_install_without_automation(monkeypatch):
    import importlib.util
    import runpy

    from reflexio_agent.tools import browser, chromium

    spec = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util, "find_spec", lambda name: None if name == "playwright" else spec(name)
    )
    lean = runpy.run_path(chromium.__file__)
    assert not lean["BROWSER_AVAILABLE"]
    for name in ("compute_driver_executable", "sync_playwright"):
        with pytest.raises(ValueError, match="--browser"):
            lean[name]()
    monkeypatch.setattr(browser, "BROWSER_AVAILABLE", False)
    with pytest.raises(ValueError, match="--browser"):
        browser.Browser([], prompt=pytest.fail).act({"op": "open", "url": "https://shop.example"})


@pytest.mark.unit
@pytest.mark.parametrize("partial", [False, True])
def test_installs_once_in_active_environment(tmp_path, monkeypatch, partial):
    revision = tmp_path / "chromium-123"
    executable = revision / "chrome-linux64" / "chrome"
    executable.parent.mkdir(parents=True)
    if partial:
        executable.touch()
    calls = []

    def install(command, **kwargs):
        calls.append(command)
        executable.touch()
        (revision / "INSTALLATION_COMPLETE").touch()

    monkeypatch.setattr(subprocess, "run", install)
    for _ in range(2):
        assert ensure_chromium(str(executable)) == str(executable)
    assert calls == [
        [sys.executable, "-B", "-m", "playwright", "install", "--no-shell", "chromium"]
    ]


@pytest.mark.unit
def test_failed_download_can_retry(tmp_path, monkeypatch):
    executable = tmp_path / "chrome"

    def fail(command, **kwargs):
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(RuntimeError, match="download failed"):
        ensure_chromium(str(executable))
    assert not executable.exists()


@pytest.mark.unit
def test_existing_headless_shell_works_without_installer(monkeypatch):
    from unittest.mock import Mock

    from reflexio_agent.tools import browser

    chromium = Mock()
    monkeypatch.setattr(browser, "ensure_chromium", lambda *_: pytest.fail("Unexpected download"))
    assert browser.launch_browser(chromium) is chromium.launch.return_value
    chromium.launch.assert_called_once_with(env={})


@pytest.mark.unit
def test_installer_success_requires_chromium_executable(tmp_path, monkeypatch):
    from reflexio_agent.tools import chromium

    monkeypatch.setattr(chromium.subprocess, "run", lambda *args, **kwargs: None)
    with pytest.raises(RuntimeError, match="executable is missing"):
        chromium.ensure_chromium(str(tmp_path / "chromium-123/chrome"))


@pytest.mark.unit
def test_installer_observes_revocation_before_and_during_download(tmp_path, monkeypatch):
    from unittest.mock import Mock

    from reflexio_agent.tools import chromium, shell

    executable = tmp_path / "firefox"
    check = Mock(side_effect=[None, ValueError("revoked")])
    command = Mock(side_effect=lambda args, **kwargs: kwargs["check"]())
    monkeypatch.setattr(shell, "command", command)
    with pytest.raises(ValueError, match="revoked"):
        chromium.install_engine("firefox", str(executable), check=check)
    assert check.call_count == 2 and command.call_count == 1
    command.side_effect = None
    command.return_value = {"returncode": 1}
    with pytest.raises(RuntimeError, match="download failed"):
        chromium.install_engine("firefox", str(executable), check=Mock())
    executable.touch()
    command.return_value = {"returncode": 0}
    assert chromium.install_engine("firefox", str(executable), check=Mock()) == str(executable)
