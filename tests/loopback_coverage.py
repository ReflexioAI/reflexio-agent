"""Supplement a fresh local coverage run when 127.0.0.2 is unavailable."""

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = [
    "tests/test_connection.py::test_picker_guards_requests_and_pairs_with_a_remote_agent",
    "tests/test_web_api.py::test_shared_service_keeps_host_settings_on_the_host",
    "tests/test_web_api.py::test_shared_listener_sheds_connections_beyond_its_worker_limit",
    "tests/test_web_api.py::test_busy_https_port_stops_startup",
]


def supplement():
    data = Path(os.getenv("COVERAGE_FILE", ".coverage"))
    if not data.is_file():
        raise SystemExit("Run the native Python coverage suite first.")
    with tempfile.TemporaryDirectory() as folder:
        context = Path(folder)
        for name in ("pyproject.toml", "uv.lock"):
            shutil.copyfile(ROOT / name, context / name)
        (context / "Dockerfile").write_text(
            """FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.10.12 /uv /bin/uv
WORKDIR /work
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project --no-cache --no-python-downloads
"""
        )
        image = subprocess.check_output(["docker", "build", "-q", folder], text=True).strip()
        # Keep paths identical for coverage.py. Only dependencies are built online.
        command = shlex.split(
            "docker run --rm --network=none --read-only --tmpfs=/tmp "
            "--cap-drop=ALL --security-opt=no-new-privileges "
            "-e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 -e PATH=/work/.venv/bin:/usr/bin:/bin"
        )
        command.extend([f"--user={os.getuid()}:{os.getgid()}", "-w", str(ROOT)])
        command.extend(["-e", f"PYTHONPATH={ROOT}/src", "-e", f"COVERAGE_FILE=/out/{data.name}"])
        command.extend(["-v", f"{folder}:/out"])
        for name in ("src", "tests", "pyproject.toml"):
            command.extend(["-v", f"{ROOT / name}:{ROOT / name}:ro"])
        run = shlex.split(
            "python -m coverage run --parallel-mode -m pytest -q -rs "
            "-p no:cacheprovider --junitxml=/out/result.xml"
        )
        subprocess.run([*command, image, *run, *CASES], check=True)
        results = ET.parse(context / "result.xml")
        passed = [
            case.get("name", "").split("[")[0]
            for case in results.iter("testcase")
            if case.find("skipped") is None
        ]
        if sorted(passed) != sorted(name.split("::")[-1] for name in CASES):
            raise SystemExit("Some loopback tests did not run. Coverage was not combined.")
        subprocess.run(
            [sys.executable, "-m", "coverage", "combine", "--append", folder], check=True
        )


if __name__ == "__main__":
    supplement()
