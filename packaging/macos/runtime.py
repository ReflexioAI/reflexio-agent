"""Keep the signed Python runtime self-contained and independent of agent sources."""

import shutil
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

# Only packages exercised with zipimport. Libraries that open paths relative
# to __file__ (e.g. Babel) and all compiled extensions stay on disk.
ARCHIVED = ("markdown_it", "prompt_toolkit", "pygments", "pytz", "rich", "tzdata")


def protect_bytecode(resources: Path) -> None:
    """Keep even external Python imports from adding files to the signed app."""
    # Python skips caching when __pycache__ is read-only. Protect just these
    # empty directories so installers can still replace and remove the app.
    for directory in {source.parent for source in resources.rglob("*.py")}:
        cache = directory / "__pycache__"
        if cache.is_symlink():
            raise ValueError(f"Unexpected cache symlink: {cache}")
        cache.mkdir(exist_ok=True)
        if any(cache.iterdir()):
            raise ValueError(f"Unexpected bundled bytecode: {cache}")
        cache.chmod(0o555)


def archive(package: Path) -> Path:
    """Write a reproducible per-package archive with no build-machine timestamps."""
    target = package.with_suffix(".zip")
    with ZipFile(target, "x") as output:
        for path in sorted(package.rglob("*")):
            if path.is_symlink() or path.suffix in {".so", ".dylib", ".pyd"}:
                raise ValueError(f"Cannot zip {path}")
            name = path.relative_to(package.parent).as_posix()
            # Explicit directories allow importlib.resources to traverse zoneinfo.
            if path.is_dir():
                output.writestr(ZipInfo(name + "/"), b"")
            else:
                output.writestr(ZipInfo(name), path.read_bytes(), compress_type=ZIP_DEFLATED)
    shutil.rmtree(package)
    return target


def compact(site: Path, agent: Path) -> None:
    """The desktop app doesn't run the dependency vendors' own test suites."""
    for dependency in ("numpy", "scipy", "mlx_audio"):
        for suite in sorted((site / dependency).rglob("tests"), reverse=True):
            if suite.is_dir():
                shutil.rmtree(suite)
    # Python -I honors path-only .pth entries in its bundled site-packages.
    # Both code and data stay within the signed application, even offline.
    entries = [agent.relative_to(site, walk_up=True).as_posix()]
    for name in ARCHIVED:
        package = site / name
        if package.is_dir():
            entries.append(archive(package).name)
    (site / "reflexio.pth").write_text("\n".join(entries) + "\n", encoding="utf-8")
