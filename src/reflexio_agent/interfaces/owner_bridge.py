"""Outbound transport for a single-owner TLS endpoint. No host admin forwarding."""

import asyncio
import ssl
import threading
from contextlib import contextmanager
from pathlib import Path


async def pump(reader, writer):
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()


async def slot(host, port, context, listener, idle_timeout=55):
    delay = 1
    while True:
        writers = []
        tasks = []
        try:
            remote, up = await asyncio.wait_for(
                asyncio.open_connection(host, port, ssl=context), 10
            )
            writers.append(up)
            if await asyncio.wait_for(remote.readexactly(1), 10) != b"R":
                raise OSError
            delay = 1
            if await asyncio.wait_for(remote.readexactly(1), idle_timeout) != b"C":
                raise OSError
            # Inject bytes into the TLS listener directly. A stopped or rebound
            # loopback port must never redirect a stream to the admin service.
            import socket

            relay, service = socket.socketpair()
            relay.setblocking(False)
            try:
                listener.process_request(service, ("127.0.0.1", 0))
                local, down = await asyncio.open_connection(sock=relay)
            except BaseException:
                relay.close()
                service.close()
                raise
            writers.append(down)
            tasks = [asyncio.create_task(pump(remote, down)), asyncio.create_task(pump(local, up))]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            for writer in writers:
                writer.close()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        if not tasks:
            await asyncio.sleep(delay)
            delay = min(30, delay * 2)


@contextmanager
def bridge(folder: Path, host: str, port: int, listener):
    context = ssl.create_default_context(cafile=str(folder / "uplink-ca.pem"))
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(
        folder / "admission.pem", folder / "admission-key.pem", password=lambda: ""
    )
    stop = threading.Event()

    async def run():
        slots = [
            asyncio.create_task(slot(host, port, context, listener, 44 + i)) for i in range(12)
        ]
        try:
            while not stop.is_set():
                await asyncio.sleep(0.25)
        finally:
            for task in slots:
                task.cancel()
            await asyncio.gather(*slots, return_exceptions=True)

    worker = threading.Thread(target=lambda: asyncio.run(run()), daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join(timeout=3)
