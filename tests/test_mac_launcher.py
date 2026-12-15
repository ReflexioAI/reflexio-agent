"""Exercise the same private pipes the packaged Electron app uses."""

import json
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from selectors import EVENT_READ, DefaultSelector

import pytest

from reflexio_agent.interfaces.connection import verify_link


@contextmanager
def launcher(root):
    script = Path(__file__).resolve().parents[1] / "packaging/macos/host.py"
    with subprocess.Popen(
        [sys.executable, "-I", "-B", "-u", str(script)],
        cwd=root,
        env={**os.environ, "REFLEXIO_HOME": str(root)},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as proc:
        try:
            assert proc.stdout and proc.stdin
            with DefaultSelector() as selector:
                selector.register(proc.stdout, EVENT_READ)
                assert selector.select(timeout=45)
            message = json.loads(proc.stdout.readline())
            yield message
            proc.stdin.write(b"q")
            proc.stdin.flush()
            assert proc.wait(timeout=30) == 0
        finally:
            if proc.poll() is None:
                proc.kill()


@pytest.mark.integration
def test_packaged_service_lifecycle(tmp_path):
    record = tmp_path / ".internal/state/service.url"
    (tmp_path / "service.url").write_text("stale")
    with launcher(tmp_path) as owner:
        assert owner["managed"] and owner["setup"]
        link = record.read_text()
        assert owner["url"].startswith(verify_link(link, local=True).split("#")[0] + "&picker=")
        (tmp_path / "config.yaml").write_text("{}")
        with launcher(tmp_path) as guest:
            assert not guest["managed"] and not guest["setup"]
        assert record.read_text() == link
        verify_link(link, local=True)
    assert not record.exists()
