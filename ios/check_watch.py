"""Exercise a disposable Watch simulator with the real client and a local faulting relay."""

import os
import subprocess
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4


def check(app: Path):
    from reflexio_agent.interfaces import dictation, watch_relay

    def sim(*args, **env):
        return subprocess.check_output(
            ["xcrun", "simctl", *args], text=True, env={**os.environ, **env}, timeout=120
        ).strip()

    session = watch_relay.Session(str(uuid4()))
    device = dict(key=os.urandom(32).hex(), session=session.id)
    packets = []

    class Relay(BaseHTTPRequestHandler):
        def do_POST(self):
            packet = self.rfile.read(int(self.headers["Content-Length"]))
            packets.append(packet)
            if attempt == 0:
                with session.run_lock():
                    body = watch_relay.answer(device, packet, demo=True)
            else:
                body = watch_relay.answer(device, packet, demo=True)
            if attempt == 1:
                return  # Lose the response after committing the turn.
            self.send_response(503 if attempt in (2, 3) else 200)
            self.end_headers()
            if attempt in (0, 4):
                self.wfile.write(body)

    udid = sim(
        "create",
        "Reflexio Recovery",
        "com.apple.CoreSimulator.SimDeviceType.Apple-Watch-Series-10-46mm",
        "com.apple.CoreSimulator.SimRuntime.watchOS-27-2",
    )
    try:
        sim("boot", udid)
        sim("bootstatus", udid)
        sim("install", udid, str(app.resolve()))
        launch = ("launch", udid, "ai.reflexio.watch")
        transcribe = Mock(return_value="Test recording")
        with (
            HTTPServer(("127.0.0.1", 0), Relay) as server,
            patch.object(dictation, "transcribe", transcribe),
        ):
            server.timeout = 30
            sim(
                *launch,
                SIMCTL_CHILD_RX_SIM_AUDIO="1",
                SIMCTL_CHILD_RX_SIM_PROMPT="test",
                SIMCTL_CHILD_RX_SIM_SETUP=f"http://127.0.0.1:{server.server_port}#rx1-{device['key']}",
            )
            for attempt in range(5):
                server.handle_request()
                assert len(packets) == attempt + 1 and packets[-1] == packets[0]
                if attempt == 1:
                    sim("terminate", udid, launch[-1])
                    sim(*launch)
            transcribe.assert_called_once_with(bytes([1]) * 16000)
            assert sum(row["kind"] == "assistant" for row in session.events()) == 1
            data = Path(sim("get_app_container", udid, launch[-1], "data"))
            pending = data / "Library/Application Support/pending-voice"
            for _ in range(50):
                if not pending.exists():
                    break
                time.sleep(0.1)
            assert not pending.exists(), "Watch failed to accept the recovered reply"
    finally:
        sim("shutdown", udid)
        sim("delete", udid)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as profile:
        os.environ["REFLEXIO_HOME"] = profile
        check(Path(sys.argv[1]))
