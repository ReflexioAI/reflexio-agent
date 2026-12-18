"""Regression checks for the signed Mac app's isolated Python layout."""

import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "packaging/macos/runtime.py"


@pytest.mark.unit
def test_stable_runtime_and_separate_agent(tmp_path):
    compact = runpy.run_path(str(SCRIPT))["compact"]
    archives = []
    for revision in ("old", "new"):
        root = tmp_path / revision / "Resources"
        agent = root / "agent"
        site = root / "python/lib/python3.12/site-packages"
        locale = site / "tzdata/zoneinfo"
        locale.mkdir(parents=True)
        (site / "tzdata/__init__.py").write_bytes(b"")
        (locale / "city").write_bytes(b"stable")
        os.utime(locale / "city", (0, 0) if revision == "old" else None)
        (site / "scipy/signal/tests").mkdir(parents=True)
        (site / "scipy/signal/tests/example.py").touch()
        (site / "scipy/signal/module.so").touch()
        (site / "custom/tests").mkdir(parents=True)
        (agent / "reflexio_agent").mkdir(parents=True)
        (agent / "reflexio_agent/__init__.py").write_text(f"revision={revision!r}")

        before = sum(p.is_file() for p in site.rglob("*"))
        compact(site, agent)
        assert sum(p.is_file() for p in site.rglob("*")) < before
        assert not (site / "scipy/signal/tests").exists()
        assert (site / "scipy/signal/module.so").is_file()
        assert (site / "custom/tests").is_dir()
        archives.append((site / "tzdata.zip").read_bytes())
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-S",
                "-c",
                """
import importlib.resources, site, sys
site.addsitedir(sys.argv[1])
import reflexio_agent
assert reflexio_agent.revision == sys.argv[2]
assert importlib.resources.files("tzdata").joinpath("zoneinfo", "city").read_bytes() == b"stable"
""",
                site,
                revision,
            ],
            check=True,
        )
    assert archives[0] == archives[1]


@pytest.mark.unit
@pytest.mark.parametrize("link", [True, False])
def test_archive_rejects_unsafe_entries(tmp_path, link):
    package = tmp_path / "tzdata"
    package.mkdir()
    if link:
        (package / "link").symlink_to(SCRIPT)
    else:
        (package / "native.so").touch()
    with pytest.raises(ValueError, match="Cannot zip"):
        runpy.run_path(str(SCRIPT))["archive"](package)
    assert package.is_dir()
