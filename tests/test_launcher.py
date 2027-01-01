"""Bounded host discovery and explicit local actions. Never launch a real app in CI."""

import tempfile
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest

from reflexio_agent.configuration.permissions import PermissionRules
from reflexio_agent.context import embeddings
from reflexio_agent.interfaces import launcher


@pytest.mark.unit
def test_spotlight_limits_and_literal_matching(monkeypatch):
    run = Mock(
        side_effect=[
            {"output": "", "returncode": 0},
            {"output": "/Users/test/Report.pdf\0/partial", "returncode": -1},
            {"output": "", "returncode": 1},
        ]
    )
    monkeypatch.setattr(launcher, "command", run)
    assert launcher.spotlight("*", False) == []
    assert launcher.spotlight("a\n", True) == []
    assert launcher.spotlight('a"b c', True) == [Path("/Users/test/Report.pdf")]
    first, second = (c.args[0] for c in run.call_args_list)
    assert first[:2] == ["/usr/bin/mdfind", "-0"]
    assert first[2] == r'kMDItemTextContent == "a\"b*"cdw && kMDItemTextContent == "c*"cdw'
    assert '"*c*"cd' in second[2]
    with pytest.raises(ValueError, match="Spotlight"):
        launcher.spotlight("report", False)


@pytest.mark.unit
def test_search_results_bind_safe_documents_and_expire(tmp_path, monkeypatch):
    service = launcher.Launcher(PermissionRules(tmp_path))
    run = Mock(return_value={"returncode": 0})
    monkeypatch.setattr(launcher, "command", run)
    preview = Mock()
    monkeypatch.setattr(launcher.subprocess, "Popen", preview)
    assert launcher.revision(Path.home() / "Library" / "file.txt") is None
    # macOS pytest temp paths are under /private, intentionally outside search.
    with tempfile.TemporaryDirectory(dir=Path.home()) as tmp:
        root = Path(tmp).resolve()
        file = root / "旅行计划.txt"
        file.write_text("one")
        link = root / "alias.txt"
        link.symlink_to(file)
        program = root / "unsafe.txt"
        program.touch()
        program.chmod(0o700)
        paths = [root / ".secret", link, program, root / "missing", file, root]
        monkeypatch.setattr(launcher, "spotlight", lambda *args: paths)
        doc, folder = service.search("旅行", False)
        assert doc["path"] == str(file)
        assert folder["path"] == str(root)

        def do(action, token=doc["token"], allowed=True):
            return service.perform(action, token, lambda: allowed)

        with pytest.raises(ValueError):
            do("open", str(file))
        with pytest.raises(InterruptedError):
            do("open", allowed=False)
        assert not run.called
        assert do("reveal")["ok"]
        assert run.call_args.args[0] == ["/usr/bin/open", "-R", str(file)]
        assert do("preview")["ok"]
        assert preview.call_args.args[0] == ["/usr/bin/qlmanage", "-p", str(file)]
        assert do("open", folder["token"])["ok"]
        run.return_value = {"returncode": 1}
        with pytest.raises(ValueError):
            do("open")
        before = run.call_count
        file.write_text("replacement")
        with pytest.raises(ValueError):
            do("open")
        paths[:] = [file] * 40
        for _ in range(17):
            assert len(service.search("旅行", True)) == 32
        assert len(service.results) == 512
        with pytest.raises(ValueError):
            do("open")
        token = next(iter(service.results))
        service.results[token] = (file, launcher.revision(file), -1000)
        with pytest.raises(ValueError):
            do("open", token)
        assert run.call_count == before


@pytest.mark.unit
def test_direct_app_launch_respects_revocation(monkeypatch, tmp_path):
    permissions = PermissionRules(tmp_path)
    service = launcher.Launcher(permissions)
    apps = launcher.desktop_apps
    monkeypatch.setattr(
        apps, "resolve_target", lambda name: ("Calculator", Path("/Calculator.app"), None)
    )
    start = Mock(return_value={"returncode": 0})
    monkeypatch.setattr(apps, "command", start)
    assert service.perform("app", "Calculator", lambda: True) == {"opened": "Calculator"}
    assert not permissions.read()["apps"]
    permissions.set("apps", "Calculator", "block")
    with pytest.raises(ValueError, match="blocked"):
        service.perform("app", "calculator", lambda: True)
    assert start.call_count == 1


@pytest.mark.unit
def test_optional_launcher_embeddings_never_send_queries_to_hosted_services(monkeypatch):
    embed = Mock(return_value=np.array([[1.0, 0], [0.79, 0.6], [0.85, 0.52], [1.0, 0]]))
    monkeypatch.setattr(embeddings, "_embed", embed)
    cfg: dict = {"memory_embedding_url": "http://127.0.0.1:8072/v1"}

    def matches():
        return embeddings.launcher_matches(cfg, "旅行", ["Health", "Flights", "Travel"])

    assert matches() == []
    cfg.update(launcher_semantic=True, memory_embedding_url="https://example.org")
    assert matches() == []
    assert not embed.called
    cfg["memory_embedding_url"] = "http://127.0.0.1:8072/v1"
    assert matches() == [2, 1]
    assert embed.call_args.args[-1][0] == "query: 旅行"
    embed.side_effect = ValueError
    assert matches() == []


@pytest.mark.unit
def test_invalid_config_disables_optional_launch_features(monkeypatch):
    monkeypatch.setattr(launcher, "read_config", Mock(side_effect=ValueError))
    assert launcher.config() == {}
    monkeypatch.setattr(launcher, "read_config", lambda: {"launcher_semantic": True})
    assert launcher.config()["launcher_semantic"]


@pytest.mark.unit
def test_app_catalog_and_bounded_artwork(monkeypatch, tmp_path):
    from types import SimpleNamespace

    app = tmp_path / "Example.app"
    app.mkdir()
    monkeypatch.setattr(launcher, "bundle_id", lambda path: "com.example.product")
    catalog = {app.stem: app, "Blocked": tmp_path / "Blocked.app"}
    assert launcher.app_catalog(catalog, {"Blocked": "block"}) == [
        {"name": app.stem, "path": str(app), "alias": "example"}
    ]
    assert launcher.app_catalog(catalog, {"Blocked": "block"}, demo=True) == [{"name": app.stem}]
    assert launcher.app_icon(tmp_path / "gone.app") == ""
    kit, quartz, picture = Mock(), Mock(), Mock()
    kit.NSWorkspace.sharedWorkspace.return_value.iconForFile_.return_value = picture
    picture.CGImageForProposedRect_context_hints_.return_value = (object(), None)
    bitmap = kit.NSBitmapImageRep.alloc.return_value.initWithCGImage_.return_value
    bitmap.representationUsingType_properties_.return_value = b"png"
    modules = {"AppKit": kit, "Quartz": quartz}
    monkeypatch.setattr(launcher, "importlib", SimpleNamespace(import_module=modules.get))
    assert launcher.app_icon(app) == launcher.app_icon(app) == "cG5n"
    assert quartz.CGBitmapContextCreate.call_args.args[1:3] == (80, 80)
    quartz.CGContextDrawImage.assert_called_once()
