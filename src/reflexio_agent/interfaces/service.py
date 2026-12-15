"""Control the local service from the CLI using its private launch record."""

import time
from urllib.parse import urlsplit

import httpx
from filelock import FileLock, Timeout

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import LegacyBusy, internal
from reflexio_agent.interfaces.connection import read_link, verify_link


def control(action: str, *, link=None):
    previous = link or read_link("service.url")
    try:
        service = urlsplit(verify_link(previous, local=True))
    except (ValueError, httpx.HTTPError):
        raise SystemExit(
            "No running local service found. Run reflexio-agent service start."
        ) from None
    origin = f"{service.scheme}://{service.netloc}"
    try:
        with httpx.Client(trust_env=False, timeout=5) as client:
            response = client.post(
                origin + "/service/" + action,
                headers={"Origin": origin, "Authorization": "Bearer " + service.fragment},
                json={},
            )
    except httpx.HTTPError:
        raise SystemExit(f"Could not request {action} from the local service.") from None
    if response.status_code == 404:
        raise SystemExit(f"The running service predates the {action} command. Stop it manually.")
    if response.status_code == 409:
        raise SystemExit(response.json()["error"])
    if response.status_code != 202:
        raise SystemExit(f"The local service rejected the {action} request.")
    deadline = time.monotonic() + 75
    while time.monotonic() < deadline:
        current = read_link("service.url")
        if action == "stop":
            if current != previous:
                try:
                    with FileLock(internal(home(), "service.lock"), timeout=0):
                        print("Reflexio service stopped.")
                        return
                except (Timeout, LegacyBusy):
                    pass
        elif current and current != previous:
            try:
                verify_link(current, local=True)
            except (ValueError, httpx.HTTPError):
                pass
            else:
                print("Reflexio service restarted.")
                return
        time.sleep(0.2)
    raise SystemExit(f"Timed out waiting for the service to {action}. Check the service terminal.")
