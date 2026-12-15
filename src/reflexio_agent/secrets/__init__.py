from contextlib import suppress

import keyring

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal

_NATIVE = {
    "keyring.backends." + name
    for name in ("macOS", "Windows", "SecretService", "kwallet", "libsecret")
}


class NoKeychain(RuntimeError):
    """No supported OS keychain was available to perform the operation."""


def credential(action: str, account: str, value: str = "") -> str:
    selected = keyring.get_keyring()
    for backend in getattr(selected, "backends", [selected]):
        if type(backend).__module__ not in _NATIVE:
            continue
        if action == "set":
            if not value:
                raise ValueError("Enter a nonempty key")
            backend.set_password("reflexio-agent", account, value)
        elif action == "delete":
            backend.delete_password("reflexio-agent", account)
        else:
            return backend.get_password("reflexio-agent", account) or ""
        with suppress(OSError):
            internal(home(), "credentials.changed").touch()
        return ""
    raise NoKeychain("Unlock or configure the operating system credential store.")
