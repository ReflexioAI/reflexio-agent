"""Regression checks for the signed Mac app's isolated Python layout."""

import os
import runpy
import stat
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "packaging/macos/runtime.py"


@pytest.mark.unit
def test_bundled_sources_resist_imports_without_launcher_flags(tmp_path):
    protect = runpy.run_path(str(SCRIPT))["protect_bytecode"]
    resources = tmp_path / "Resources"
    modules = {"app": "host", "agent/example": "agent", "python/lib/vendor": "dependency"}
    for folder, module in modules.items():
        directory = resources / folder
        directory.mkdir(parents=True)
        (directory / f"{module}.py").write_text("value = 42")
    protect(resources)
    for folder in modules:
        cache = resources / folder / "__pycache__"
        assert cache.read_bytes() == b""
        assert cache.stat().st_mode & stat.S_IWUSR
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-c",
            """
import sys
assert not sys.dont_write_bytecode
sys.path[:0] = sys.argv[1:]
import host, agent, dependency
assert host.value == agent.value == dependency.value == 42
""",
            *(resources / folder for folder in modules),
        ],
        check=True,
    )
    assert not list(resources.rglob("*.pyc"))
    # An installer must still be able to remove the old app.
    for folder in modules:
        (resources / folder / "__pycache__").unlink()


@pytest.mark.unit
def test_protection_rejects_existing_cache_content_and_symlinks(tmp_path):
    protect = runpy.run_path(str(SCRIPT))["protect_bytecode"]
    (tmp_path / "module.py").touch()
    cache = tmp_path / "__pycache__"
    target = tmp_path / "other"
    target.mkdir()
    cache.symlink_to(target)
    with pytest.raises(ValueError, match="symlink"):
        protect(tmp_path)
    assert target.stat().st_mode & 0o200
    cache.unlink()
    cache.mkdir()
    (cache / "old.pyc").touch()
    with pytest.raises(ValueError, match="bytecode"):
        protect(tmp_path)
    assert (cache / "old.pyc").exists()


@pytest.mark.unit
def test_release_inspects_cache_permissions_in_the_zip(tmp_path):
    verify = runpy.run_path(str(SCRIPT.with_name("release.py")))["verify_bytecode_protection"]
    archive = tmp_path / "update.zip"
    directory = "Reflexio Agent.app/Contents/Resources/agent/"
    for mode in (None, stat.S_IFDIR | 0o555, stat.S_IFREG | 0o444, stat.S_IFREG | 0o644):
        with ZipFile(archive, "w") as package:
            package.writestr(directory + "module.py", "")
            if mode:
                marker = ZipInfo(directory + "__pycache__")
                marker.external_attr = mode << 16
                package.writestr(marker, b"")
        if mode == stat.S_IFREG | 0o644:
            verify(archive)
        else:
            with pytest.raises(ValueError, match="bytecode protection"):
                verify(archive)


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
