import subprocess
import sys
import time
from urllib.parse import urlsplit

import httpx
import pytest

from reflexio_agent.interfaces.connection import read_link, verify_link

CLI = [sys.executable, "-c", "from reflexio_agent.cli import agent_main; agent_main()"]


def service_command(action):
    return subprocess.run([*CLI, "service", action], capture_output=True, text=True, timeout=40)


@pytest.mark.integration
def test_service_commands_restart_and_stop_an_idle_service(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    gate = tmp_path / "continue"
    script = """
import time
from reflexio_agent.cli import agent_main
from reflexio_agent.configuration import home
from reflexio_agent.models import Requests
ask = Requests.ask
def with_pause(self, messages, purpose, **kwargs):
    if purpose == "chat":
        (home() / "paused").touch()
        while not (home() / "continue").exists():
            time.sleep(.02)
    return ask(self, messages, purpose, **kwargs)
Requests.ask = with_pause
agent_main()
"""

    missing = service_command("restart")
    assert missing.returncode == 1
    assert "No running local service" in missing.stderr

    with (
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                script,
                "service",
                "start",
                "--demo",
                "--local-only",
                "--no-host-commands",
                "--port",
                "0",
            ],
            stdout=subprocess.PIPE,
            text=True,
        ) as process,
        httpx.Client(trust_env=False, timeout=5) as client,
    ):
        try:
            assert process.stdout
            launch = process.stdout.readline().strip()
            previous = read_link("service.url")
            url = urlsplit(verify_link(previous, local=True))
            origin = f"{url.scheme}://{url.netloc}"
            headers = {"Origin": origin, "Authorization": "Bearer " + url.fragment}
            assert client.get(origin + "/host", headers=headers).json()["hostCommands"] is False
            local_key = client.post(
                origin + "/local-start",
                headers={"Origin": origin},
                json={"code": launch.rpartition("#")[2]},
            ).json()["access"]
            assert (
                client.post(
                    origin + "/service/restart",
                    headers={"Origin": origin, "Authorization": "Bearer " + local_key},
                    json={},
                ).status_code
                == 403
            )
            session = client.post(
                origin + "/send", headers=headers, json={"text": "Keep this chat"}
            ).json()
            for _ in range(250):
                if (tmp_path / "paused").exists():
                    break
                time.sleep(0.02)
            assert (tmp_path / "paused").is_file()
            for action in ("restart", "stop"):
                busy = service_command(action)
                assert busy.returncode == 1
                assert "The service is busy" in busy.stderr
            assert read_link("service.url") == previous
            gate.touch()
            idle = False
            for _ in range(250):
                reply = client.get(
                    origin + "/" + session,
                    headers={**headers, "X-Reflexio-Render": "markdown"},
                )
                idle = reply.headers["X-Reflexio-Working"] == "0"
                if idle:
                    break
                time.sleep(0.02)
            assert idle

            restarted = service_command("restart")
            assert restarted.returncode == 0, restarted.stderr
            assert "Reflexio service restarted." in restarted.stdout
            current = read_link("service.url")
            assert current != previous
            assert process.poll() is None
            url = urlsplit(verify_link(current, local=True))
            origin = f"{url.scheme}://{url.netloc}"
            assert client.get(origin + "/host", headers=headers).status_code == 403
            headers["Authorization"] = "Bearer " + url.fragment
            assert client.get(origin + "/host", headers=headers).json()["hostCommands"] is False
            events = client.get(origin + "/" + session, headers=headers).json()
            assert any(e["kind"] == "assistant" and "Keep this chat" in e["data"] for e in events)
            stopped = service_command("stop")
            assert stopped.returncode == 0, stopped.stderr
            assert "Reflexio service stopped." in stopped.stdout
            assert process.wait(timeout=5) == 0
            assert not read_link("service.url")
            with pytest.raises(httpx.ConnectError):
                client.get(origin + "/host", headers=headers)
        finally:
            gate.touch()
            process.terminate()


@pytest.mark.integration
def test_service_using_temporary_key_can_stop_but_cannot_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    with subprocess.Popen(
        [*CLI, "service", "start", "--demo", "--session-key", "--local-only", "--port", "0"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        text=True,
    ) as process:
        try:
            assert process.stdin and process.stdout
            process.stdin.write("fixture\n")
            process.stdin.flush()
            assert process.stdout.readline().startswith("Open on this computer")
            result = service_command("restart")
            assert result.returncode == 1
            assert "stopped and started manually" in result.stderr
            assert service_command("stop").returncode == 0
            assert process.wait(timeout=5) == 0
        finally:
            process.terminate()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("status", "message"),
    [
        (None, "Could not request stop"),
        (404, "predates the stop command"),
        (500, "rejected the stop request"),
    ],
)
def test_service_control_reports_unavailable_or_older_service(monkeypatch, status, message):
    from reflexio_agent.interfaces import service

    url = "http://127.0.0.1:8765/#fixture"
    monkeypatch.setattr(service, "read_link", lambda name: url)
    monkeypatch.setattr(service, "verify_link", lambda link, local: link)

    def respond(request):
        assert request.url.path == "/service/stop"
        assert request.headers["Authorization"] == "Bearer fixture"
        if status is None:
            raise httpx.ConnectError("offline")
        return httpx.Response(status)

    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(service.httpx, "Client", lambda **kwargs: client)
    with pytest.raises(SystemExit, match=message):
        service.control("stop")


@pytest.mark.unit
def test_service_restart_waits_for_verified_replacement(monkeypatch):
    from types import SimpleNamespace

    from reflexio_agent.interfaces import service

    previous = "http://127.0.0.1:8765/#previous"
    replacement = "http://127.0.0.1:8765/#replacement"
    links = iter([previous, replacement, replacement])
    monkeypatch.setattr(service, "read_link", lambda name: next(links))

    def verify(link, local):
        if link == replacement:
            raise ValueError("Service has not started")
        return link

    monkeypatch.setattr(service, "verify_link", verify)
    times = iter([0, 1, 2, 76])
    monkeypatch.setattr(
        service, "time", SimpleNamespace(monotonic=lambda: next(times), sleep=lambda _: None)
    )
    client = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(202)))
    monkeypatch.setattr(service.httpx, "Client", lambda **kwargs: client)
    with pytest.raises(SystemExit, match="Timed out waiting for the service to restart"):
        service.control("restart")
