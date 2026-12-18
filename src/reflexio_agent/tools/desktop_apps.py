import sys
from pathlib import Path

from reflexio_agent.configuration.permissions import (
    OPTIONAL_APPS,
    SUPPORTED_APPS,
    app_path,
    bundle_id,
    discover_apps,
    resolve_app,
)
from reflexio_agent.tools.shell import command


def resolve_target(name: str) -> tuple[str, Path, str | None]:
    if sys.platform != "darwin" or not isinstance(name, str):
        raise ValueError("Choose a supported Mac app.")
    installed = {} if name in SUPPORTED_APPS else discover_apps()
    name = resolve_app(name, installed)
    extra = name not in SUPPORTED_APPS
    target = installed.get(name) if extra else app_path(name)
    if not target or (name in OPTIONAL_APPS and not target.is_dir()):
        raise ValueError("Choose a supported Mac app.")
    identity = bundle_id(target) if extra else None
    if extra and not identity:
        raise ValueError("Check the installed app and try again.")
    return name, target, identity


def verify_target(name, target, identity):
    if identity and (discover_apps().get(name) != target or bundle_id(target) != identity):
        raise ValueError("The installed app changed. Try again.")
    if name in OPTIONAL_APPS:
        from reflexio_agent.tools.mac_control import validate_bundle

        validate_bundle(name)


def open_app(name, approve, check):
    name, target, identity = resolve_target(name)
    approve("app", name, None)
    check()
    verify_target(name, target, identity)
    result = command(["/usr/bin/open", "-a", str(target)], timeout=10, check=check)
    if result["returncode"]:
        raise ValueError(f"Could not open {name} on the Mac.")
    return {"opened": name}
