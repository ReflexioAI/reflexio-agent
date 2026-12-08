"""DNS-SD announcements for agents that opt into LAN sharing."""

import socket
import time
from contextlib import ExitStack
from ipaddress import IPv4Address

from zeroconf import IPVersion, ServiceBrowser, ServiceInfo, ServiceListener, Zeroconf

TYPE = "_reflexio._tcp.local."


def advertise(stack: ExitStack, addresses: list[str], port: int):
    name = socket.gethostname().split(".")[0][:40].replace(".", "-") or "Reflexio"
    info = ServiceInfo(
        TYPE,
        f"{name}.{TYPE}",
        port=port,
        parsed_addresses=addresses,
        server=f"{name}.local.",
    )
    mdns = Zeroconf(interfaces=addresses, ip_version=IPVersion.V4Only)
    stack.callback(mdns.close)
    mdns.register_service(info, allow_name_change=True)
    stack.callback(mdns.unregister_service, info)


def find_agents():
    names: set[str] = set()

    class Listener(ServiceListener):
        def add_service(self, zc, type_, name):
            if len(names) < 32:
                names.add(name)

        def update_service(self, zc, type_, name):
            self.add_service(zc, type_, name)

        def remove_service(self, zc, type_, name):
            names.discard(name)

    with Zeroconf(ip_version=IPVersion.V4Only) as mdns:
        browser = ServiceBrowser(mdns, TYPE, Listener())
        try:
            time.sleep(1.5)
        finally:
            browser.cancel()
        agents = []
        deadline = time.monotonic() + 2
        for name in sorted(names):
            remaining = int(1000 * (deadline - time.monotonic()))
            if remaining <= 0:
                break
            info = mdns.get_service_info(TYPE, name, timeout=min(400, remaining))
            if info and info.port:
                for ip in info.parsed_addresses(IPVersion.V4Only):
                    addr = IPv4Address(ip)
                    if addr.is_private and not addr.is_unspecified and not addr.is_loopback:
                        agents.append(
                            {
                                "name": name.removesuffix("." + TYPE),
                                "url": f"http://{ip}:{info.port}",
                            }
                        )
        return agents
