import pytest

from reflexio_agent.interfaces import dashboard


@pytest.mark.unit
def test_dashboard_skips_oversized_and_non_file_memories(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "small.md").write_text("Prefers tea")
    (memory / "large.md").write_bytes(b"x" * (dashboard.MAX_BODY + 1))
    (memory / "folder.md").mkdir()
    assert [item["name"] for item in dashboard.entries("memory")] == ["small"]
    assert dashboard.entry("memory", "large", "installed") is None
    assert dashboard.entry("memory", "folder", "installed") is None
    item = dashboard.entry("memory", "small", "installed")
    assert item is not None and item["body"] == "Prefers tea"


@pytest.mark.unit
def test_dashboard_rejects_a_memory_that_grows_while_being_read(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    path = tmp_path / "memory" / "notes.md"
    path.parent.mkdir()
    path.write_text("short")

    class ConcurrentWriter:
        """Model another process appending between the size check and the read."""

        def stat(self):
            info = path.stat()
            path.write_bytes(b"x" * (dashboard.MAX_BODY + 1))
            return info

        def open(self, mode):
            return path.open(mode)

    monkeypatch.setattr(dashboard, "target", lambda kind, name: ConcurrentWriter())
    assert dashboard.entry("memory", "notes", "installed") is None
    assert dashboard.entry("memory", "notes", "installed", detail=False) is None
