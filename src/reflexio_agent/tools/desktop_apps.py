import sys

from reflexio_agent.configuration.permissions import OPTIONAL_APPS, app_path, installed_apps
from reflexio_agent.tools.shell import command


def open_app(name, approve, check):
    if sys.platform != "darwin" or not isinstance(name, str) or name not in installed_apps():
        raise ValueError("Choose a supported Mac app.")
    approve("app", name, None)
    check()
    target = app_path(name)
    if name in OPTIONAL_APPS:
        from reflexio_agent.tools.mac_control import validate_bundle

        validate_bundle(name)
    result = command(["/usr/bin/open", "-a", str(target)], timeout=10, check=check)
    if result["returncode"]:
        raise ValueError(f"Could not open {name} on the Mac.")
    return {"opened": name}
