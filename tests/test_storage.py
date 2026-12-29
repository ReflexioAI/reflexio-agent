import sqlite3
from contextlib import closing

import pytest
from filelock import FileLock

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import LegacyBusy, internal, prepare
from reflexio_agent.interfaces.connection import read_link
from reflexio_agent.tools import tasks

pytestmark = pytest.mark.integration


def test_migrate_known_paths_only(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    keep = (
        "config.yaml",
        "AGENTS.md",
        "unknown.lock",
        "service-custom.log",
        "personal-integrations.json",
    )
    for name in keep:
        (tmp_path / name).write_text("unchanged")
    for folder in ("tls", "remote", "sessions", "tasks", "notes", "tools"):
        (tmp_path / folder).mkdir()
    (tmp_path / "service-1234_abz.log").write_text("log")
    (tmp_path / "permissions.json").write_text("{}")
    (tmp_path / "workspaces/session").mkdir(parents=True)
    (tmp_path / "workspaces/session/file").write_text("work")
    (tmp_path / "memory-search.sqlite3-wal").write_bytes(b"wal")
    (tmp_path / ".trash").mkdir()
    with closing(sqlite3.connect(tmp_path / "usage.sqlite3")) as db:
        db.execute("CREATE TABLE totals AS SELECT 42 AS tokens")
    root = home()
    base = root / ".internal"
    assert (base / "logs/service-1234_abz.log").read_text() == "log"
    assert (base / "workspaces/session/file").read_text() == "work"
    assert (base / "state/permissions.json").read_text() == "{}"
    assert (base / "indexes/memory-search.sqlite3-wal").read_bytes() == b"wal"
    assert (base / "trash").is_dir()
    with closing(sqlite3.connect(base / "state/usage.sqlite3")) as db:
        assert db.execute("SELECT tokens FROM totals").fetchone() == (42,)
    prepare.cache_clear()
    assert home() == root
    assert all((root / name).read_text() == "unchanged" for name in keep)
    assert {p.name for p in root.iterdir() if p.is_dir()} == {
        ".internal",
        "tls",
        "remote",
        "sessions",
        "tasks",
        "notes",
        "tools",
    }
    assert not (root / "usage.sqlite3").exists()


def test_busy_legacy_service_can_still_stop(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    (tmp_path / "service.url").write_text("legacy")
    (tmp_path / "appearance").write_text("dark")
    with FileLock(tmp_path / "service.lock"):
        with pytest.raises(LegacyBusy):
            read_link("appearance")
        assert read_link("service.url") == "legacy"
        assert (tmp_path / "appearance").exists()
    assert read_link("appearance") == "dark"
    assert not (tmp_path / "service.lock").exists()


def test_conflicts_and_links_preserve_both_copies(tmp_path):
    state = tmp_path / ".internal/state"
    state.mkdir(parents=True)
    (tmp_path / "appearance").write_text("dark")
    (tmp_path / "profile-view.json").write_text("original")
    (state / "profile-view.json").write_text("new")
    with pytest.raises(SystemExit, match="conflict"):
        prepare(tmp_path)
    assert (tmp_path / "appearance").exists()
    assert (state / "profile-view.json").read_text() == "new"
    assert (tmp_path / "profile-view.json").read_text() == "original"
    (state / "profile-view.json").unlink()
    state.rmdir()
    state.symlink_to(tmp_path)
    with pytest.raises(SystemExit, match="local directory"):
        prepare(tmp_path)


def test_interrupted_move_resumes(tmp_path, monkeypatch):
    for name in ("profile-view.json", "permissions.json"):
        (tmp_path / name).write_text(name)
    rename = type(tmp_path).rename
    moved = []

    def interrupt(path, target):
        if moved:
            raise OSError("interruption")
        moved.append(path)
        return rename(path, target)

    with monkeypatch.context() as patch:
        patch.setattr(type(tmp_path), "rename", interrupt)
        with pytest.raises(OSError, match="interruption"):
            prepare(tmp_path)
    for name in ("profile-view.json", "permissions.json"):
        assert internal(tmp_path, name).read_text() == name


def test_task_recovery_is_internal(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    uid = tasks.sidebar("create", "Laundry")["created"]
    tasks.execute({"op": "delete", "id": uid})
    assert list((tmp_path / ".internal/trash").glob("*/*.ics"))
    assert not (tmp_path / ".trash").exists()
