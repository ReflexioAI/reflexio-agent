"""Control the local service from the CLI using its private launch record."""

import time
from urllib.parse import urlsplit

import httpx

from reflexio_agent.interfaces.connection import read_link, verify_link


def restart():
    previous = read_link("service.url")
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
                origin + "/service/restart",
                headers={"Origin": origin, "Authorization": "Bearer " + service.fragment},
                json={},
            )
    except httpx.HTTPError:
        raise SystemExit("Could not request a restart from the local service.") from None
    if response.status_code == 404:
        raise SystemExit(
            "The running service predates the restart command. Stop it and run reflexio-agent service start."
        )
    if response.status_code == 409:
        raise SystemExit(response.json()["error"])
    if response.status_code != 202:
        raise SystemExit("The local service rejected the restart.")
    deadline = time.monotonic() + 75
    while time.monotonic() < deadline:
        current = read_link("service.url")
        if current and current != previous:
            try:
                verify_link(current, local=True)
            except (ValueError, httpx.HTTPError):
                pass
            else:
                print("Reflexio service restarted.")
                return
        time.sleep(0.2)
    raise SystemExit("Timed out waiting for the service to restart. Check the service terminal.")
