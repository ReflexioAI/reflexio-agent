import sys

from reflexio_agent.configuration.permissions import SUPPORTED_APPS
from reflexio_agent.tools.shell import command


def open_app(name, approve, check):
    if sys.platform != "darwin" or not isinstance(name, str) or name not in SUPPORTED_APPS:
        raise ValueError("Choose a supported Mac app.")
    approve("app", name, None)
    check()
    result = command(
        ["/usr/bin/open", "-a", f"/System/Applications/{name}.app"], timeout=10, check=check
    )
    if result["returncode"]:
        raise ValueError(f"Could not open {name} on the Mac.")
    return {"opened": name}
