import plistlib
import runpy
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

VERSION = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "packaging/macos/apple_version.py")
)


@pytest.mark.unit
def test_parallel_apple_builds_and_clock_rollback(tmp_path, monkeypatch):
    counter = tmp_path / "counter"
    counter.write_text("19998")
    monkeypatch.setattr(time, "time", lambda: 0)
    with ThreadPoolExecutor(3) as pool:
        builds = list(pool.map(VERSION["allocate"], [counter] * 3))
    assert sorted(builds) == ["1.99.99", "2.0.0", "2.0.1"]


@pytest.mark.unit
def test_apple_distribution_rejects_stale_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setitem(VERSION["identity"].__globals__, "revision", lambda: "b" * 40)
    info = VERSION["identity"]()
    info["CFBundleIdentifier"] = "ai.reflexio.iphone"
    path = tmp_path / "Info.plist"
    path.write_bytes(plistlib.dumps(info))
    verify = VERSION["verify"]
    build = verify(path, "1")
    for previous in [build, "9999.99.99"]:
        with pytest.raises(ValueError, match="Duplicate"):
            verify(path, previous)
    assert VERSION["reserve"](path, "1") == build
    with pytest.raises(ValueError, match="Duplicate"):
        VERSION["reserve"](path, "1")
    for key in ["CFBundleVersion", "CFBundleShortVersionString", "ReflexioRevision"]:
        path.write_bytes(plistlib.dumps({**info, key: "old"}))
        with pytest.raises(ValueError):
            verify(path, "1")
