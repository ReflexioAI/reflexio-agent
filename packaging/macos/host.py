"""Serve one local profile or attach the desktop picker to its existing service."""

import json
import os
import threading
from pathlib import Path

import httpx

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.interfaces.connection import open_client, read_link, verify_link
from reflexio_agent.interfaces.service import control


def running():
    try:
        verify_link(read_link("service.url"), local=True)
    except (ValueError, httpx.HTTPError, OSError):
        return False
    return True


def main():
    os.umask(0o077)
    # Reserve the private pipe for launcher messages, even if a dependency prints.
    output = os.fdopen(os.dup(1), "w", buffering=1)
    with open(os.devnull, "w") as sink:
        os.dup2(sink.fileno(), 1)
    first = not internal(home(), "first-desktop-launch").exists() and not any(
        (home() / name).exists() for name in ("config.yaml", ".env")
    )

    def client(owned=None):
        def launch(url):
            if "?client=desktop" not in url:
                raise RuntimeError("Local service did not respond")
            print(json.dumps(dict(url=url, managed=bool(owned), setup=first)), file=output)
            while True:
                command = os.read(0, 1)
                if owned:
                    try:
                        control("stop", link=owned)
                    except SystemExit as error:
                        if command:
                            print(json.dumps(dict(error=str(error))), file=output)
                            continue
                return

        open_client(launch)

    if running():
        client()
        return

    # The packaged app has no terminal environment on a normal Finder launch.
    # Require an explicit per-profile opt-in. Keep TLS keys outside the profile.
    marker = internal(home(), "service.url").parent / "owner-relay"
    if marker.is_file() and not os.environ.get("REFLEXIO_OWNER_ORIGIN"):
        tls = Path.home() / "Library/Application Support/Reflexio/OwnerRelay"
        os.environ.update(
            REFLEXIO_OWNER_TLS=str(tls),
            REFLEXIO_OWNER_ORIGIN="https://relay.reflexio.ai:9443",
            REFLEXIO_OWNER_UPLINK="relay.reflexio.ai:9444",
            REFLEXIO_OWNER_PORT="0",
        )

    from reflexio_agent.interfaces.web import serve

    def ready(link):
        threading.Thread(target=client, args=(link,), daemon=True).start()

    try:
        serve(0, False, "", lan=False, on_ready=ready, manage_sharing=True)
    except SystemExit:
        # Another launcher can win the service lock during imports.
        if not running():
            raise
        client()


if __name__ == "__main__":
    main()
