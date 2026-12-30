"""Synthetic coding clients for setup, denial, stale approvals and text boundaries."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexio_agent.subagents import specialists as clients

pytestmark = pytest.mark.integration


@pytest.fixture
def job(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "profile"))
    program = tmp_path / "npm"
    program.write_text("test executable")
    program.chmod(0o700)
    monkeypatch.setattr(clients.shutil, "which", lambda *a, **kw: str(program))
    return SimpleNamespace(
        args={"agent": "codex"},
        label="Codex",
        review=Mock(),
        progress=Mock(),
        check=Mock(),
        base="base",
        head=lambda: "base",
        source=tmp_path,
        executable=str(program),
        binary=(0, 0, program.stat().st_ctime_ns),
    )


def fake_install(args, **kwargs):
    assert kwargs["env"]["HOME"] == str(kwargs["cwd"])
    if args[1] == "--version":
        return dict(returncode=0, output=Path(args[0]).read_text())
    assert "--ignore-scripts" in args and args[-1] in clients.CLIENTS.values()
    prefix = Path(kwargs["cwd"])
    target = prefix / "bin/codex"
    if args[-1] == clients.CLIENTS["claude"]:
        target = (
            prefix
            / "lib/node_modules/@anthropic-ai/claude-code"
            / "node_modules/@anthropic-ai/claude-code-native/claude"
        )
        (prefix / "bin").mkdir()
        (prefix / "bin/claude").write_text("placeholder")
    target.parent.mkdir(parents=True)
    target.write_text(target.name)
    target.chmod(0o700)
    return dict(returncode=0)


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_setup_and_authentication(job, monkeypatch, agent):
    job.args["agent"] = agent
    assert clients.find(agent) == job.executable
    monkeypatch.setattr(clients, "command", fake_install)
    executable = clients.install(job)
    assert clients.find(agent) == executable
    assert Path(executable).read_text() == agent
    assert job.review.call_args.args[0]["operation"] == "install"
    with pytest.raises(ValueError, match="changed"):
        clients.install(job)
    mock = Mock(side_effect=[dict(returncode=i) for i in (1, 0, 0)])
    monkeypatch.setattr(clients, "command", mock)
    clients.authenticate(job)
    assert job.review.call_args.args[0]["operation"] == "login"
    assert mock.call_count == 3
    assert mock.call_args_list[1].args[0][-1] == "login"
    mock.side_effect = [dict(returncode=0)]
    clients.authenticate(job)
    mock.side_effect = [dict(returncode=1)] * 2
    with pytest.raises(ValueError, match="verify"):
        clients.authenticate(job)
    job.binary = (0, 0, 0)
    with pytest.raises(ValueError, match="changed"):
        clients.authenticate(job)


def test_denied_stale_and_invalid(job, monkeypatch):
    mock = Mock(return_value=dict(returncode=1))
    monkeypatch.setattr(clients, "command", mock)
    folder = clients.runtime("codex")
    job.review.side_effect = PermissionError("blocked")
    with pytest.raises(PermissionError):
        clients.install(job)
    mock.assert_not_called()
    job.review.side_effect = None
    with pytest.raises(ValueError, match="failed"):
        clients.install(job)
    job.args["agent"] = "claude"
    mock.return_value = dict(returncode=0)
    with pytest.raises(ValueError, match="No matching"):
        clients.install(job)
    job.args["agent"] = "codex"

    def invalid(args, **kwargs):
        return (
            dict(returncode=0, output="placeholder")
            if args[1] == "--version"
            else fake_install(args, **kwargs)
        )

    monkeypatch.setattr(clients, "command", invalid)
    with pytest.raises(ValueError, match="version"):
        clients.install(job)
    monkeypatch.setattr(clients, "command", fake_install)
    job.head = lambda: "moved"
    with pytest.raises(ValueError, match="changed"):
        clients.install(job)
    assert not folder.exists()
    folder.symlink_to(job.source)
    with pytest.raises(ValueError, match="directory"):
        clients.find("codex")
    folder.unlink()
    (folder / "bin").mkdir(parents=True)
    (folder / "bin/codex").symlink_to(job.executable)
    with pytest.raises(ValueError, match="executable"):
        clients.find("codex")
    monkeypatch.setattr(clients.shutil, "which", lambda *a, **kw: None)
    with pytest.raises(ValueError, match="npm"):
        clients.install(job)


def test_claude_proposal(job, monkeypatch):
    folder = job.source / "checkout"
    folder.mkdir()
    file = folder / "hello"
    file.write_text("old")

    def run(files):
        mock = Mock(
            return_value=dict(
                returncode=0, output=json.dumps(dict(result=json.dumps(dict(files=files))))
            )
        )
        monkeypatch.setattr(clients, "command", mock)
        clients.claude(job.executable, folder, "task", job.check, job.progress)
        assert "--restricted" in mock.call_args.args[0]
        assert json.loads(mock.call_args.kwargs["stdin"])["files"] == {"hello": "old"}

    for files in ({"../escape": "bad"}, {"hello": 1}, {}):
        with pytest.raises(ValueError, match="usable"):
            run(files)
    run({"hello": "fixed"})
    assert file.read_text() == "fixed"
    file.write_text("x" * 180001)
    with pytest.raises(ValueError, match="smaller"):
        run({})


def test_opencode_managed_model(job, monkeypatch):
    from reflexio_agent.configuration import model_server, ollama
    from reflexio_agent.subagents import opencode

    config = dict(base_url=ollama.ENDPOINT, model="group/model:tag", model_server={"id": "local"})
    job.env = SimpleNamespace(requests=SimpleNamespace(config=config))
    check = Mock()
    monkeypatch.setattr(model_server, "check_destination", check)
    monkeypatch.setattr(opencode.local_setup, "inventory", lambda _: {"group/model:tag": "id"})
    assert opencode.resolve(job)["identity"] == "id"
    check.assert_called_once_with(ollama.ENDPOINT, connection="local")


def test_opencode_contract(job, monkeypatch):
    from reflexio_agent.subagents import opencode

    target = dict(endpoint=opencode.DEFAULT, model="example", identity="local")
    job.env = SimpleNamespace(
        requests=SimpleNamespace(config=dict(base_url=target["endpoint"], model="example"))
    )
    monkeypatch.setattr(opencode.local_setup, "inventory", lambda endpoint: {"example": "local"})
    assert opencode.resolve(job) == target
    job.args["model"] = "../other"
    with pytest.raises(ValueError, match="Ollama"):
        opencode.resolve(job)
    folder = job.source / "checkout"
    folder.mkdir()
    (folder / "hello").write_text("old")
    events = [
        dict(type="step_start"),
        dict(type="text", part=dict(text='```json\n{"files":{"hello":"new"}}\n```')),
        dict(type="step_finish", part=dict(reason="stop")),
    ]

    def call(args, **kwargs):
        assert Path(kwargs["cwd"]) != folder
        env = kwargs["env"]
        assert Path(env["HOME"]) == Path(kwargs["cwd"])
        config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
        assert config["permission"] == {"*": "deny"}
        assert config["enabled_providers"] == ["ollama"]
        if args[1] == "--version":
            return dict(returncode=0, output=opencode.VERSION)
        assert "--pure" in args and args[-1] == "ollama/example"
        assert json.loads(kwargs["stdin"])["files"] == {"hello": "old"}
        return dict(returncode=0, output="\n".join(map(json.dumps, events)))

    monkeypatch.setattr(opencode, "command", call)
    recheck = Mock(side_effect=ValueError("Source changed"))

    def run():
        clients.local(
            "client", folder, "task", job.check, job.progress, target=target, validate=recheck
        )

    with pytest.raises(ValueError, match="Source changed"):
        run()
    # Revocation can arrive while the approved model is being looked up.
    probe = Mock(side_effect=call)
    monkeypatch.setattr(opencode, "command", probe)
    recheck.side_effect = lambda: setattr(job.check, "side_effect", InterruptedError("Cancelled"))
    with pytest.raises(InterruptedError):
        run()
    assert [c.args[0][1] for c in probe.call_args_list] == ["--version"]
    job.check.side_effect = None
    recheck.side_effect = None
    events.insert(1, dict(type="tool_use"))
    with pytest.raises(ValueError, match="usable"):
        run()
    events.pop(1)
    run()
    assert (folder / "hello").read_text() == "new"
    monkeypatch.setattr(opencode, "command", lambda *_a, **_kw: dict(returncode=0, output="2.0"))
    with pytest.raises(OSError, match=opencode.VERSION):
        run()
    monkeypatch.setattr(
        opencode,
        "command",
        Mock(
            side_effect=[
                dict(returncode=0, output=opencode.VERSION),
                dict(returncode=-1, output="", exception_info="Command timed out"),
            ]
        ),
    )
    with pytest.raises(OSError, match="timed out"):
        run()


def test_opencode_install(job, monkeypatch):
    job.args["agent"] = "opencode"
    monkeypatch.setattr("platform.machine", lambda: "x86_64")
    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.setattr("platform.libc_ver", lambda: ("glibc", "2.35"))

    def run(args, **kwargs):
        if args[1] == "--version":
            return dict(returncode=0, output=clients.opencode.VERSION)
        root = Path(kwargs["cwd"]) / "lib/node_modules/opencode-ai/node_modules"
        for suffix in ("", "-baseline", "-musl", "-baseline-musl"):
            binary = root / ("opencode-linux-x64" + suffix) / "bin/opencode"
            binary.parent.mkdir(parents=True)
            binary.write_text("example")
            binary.chmod(0o700)
        (Path(kwargs["cwd"]) / "bin").mkdir()
        return dict(returncode=0)

    monkeypatch.setattr(clients, "command", run)
    installed = clients.install(job)
    assert installed == clients.find("opencode")
    assert "opencode-linux-x64-baseline" in Path(installed).resolve().parts
    monkeypatch.setattr("platform.libc_ver", lambda: ("musl", ""))
    assert clients.opencode.native_package() == "opencode-linux-x64-baseline-musl"
    monkeypatch.setattr("platform.system", lambda: "Darwin")
    monkeypatch.setattr("platform.machine", lambda: "arm64")
    assert clients.opencode.native_package() == "opencode-darwin-arm64"
    monkeypatch.setattr("platform.machine", lambda: "unknown")
    with pytest.raises(ValueError, match="installer"):
        clients.opencode.native_package()
