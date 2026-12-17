"""One opaque duplex stream per admitted host. No HTTP access to the agent."""

import asyncio
import hashlib
import re
import sys
from pathlib import Path

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed


def broker(approved):
    waiting = {}
    active = set()

    async def handle(ws):
        match = re.fullmatch(r"/v2/(host|phone)/([a-f0-9]{64})", ws.request.path)
        if not match or ws.request.headers.get_all("Origin"):
            return await ws.close(1008)
        role, route = match.groups()
        if role == "phone":
            pending = waiting.pop(route, None)
            if pending is None or pending.done():
                return await ws.close(1008)
            pending.set_result(ws)
            return await ws.wait_closed()

        auth = ws.request.headers.get_all("Authorization")
        token = re.fullmatch(r"Bearer ([a-f0-9]{64})", auth[0]) if len(auth) == 1 else None
        if not token:
            return await ws.close(1008)
        fingerprint = hashlib.sha256(token[1].encode()).hexdigest()
        if fingerprint not in approved or fingerprint in active or route in waiting:
            return await ws.close(1008)
        active.add(fingerprint)
        pending = waiting[route] = asyncio.get_running_loop().create_future()
        tasks = []
        try:
            await ws.send(b"ready")
            closed = asyncio.create_task(ws.wait_closed())
            tasks.append(closed)
            await asyncio.wait([pending, closed], timeout=300, return_when=asyncio.FIRST_COMPLETED)
            if not pending.done():
                return
            phone = pending.result()

            async def forward(source, target):
                async for packet in source:
                    if not isinstance(packet, bytes):
                        return
                    await target.send(packet)

            tasks.extend(
                [asyncio.create_task(forward(ws, phone)), asyncio.create_task(forward(phone, ws))]
            )
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except ConnectionClosed:
            pass
        finally:
            active.discard(fingerprint)
            if waiting.get(route) is pending:
                del waiting[route]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if pending.done():
                await pending.result().close()

    return handle


async def main():
    approved = set(Path(sys.argv[1]).read_text().split())
    if not approved or not all(re.fullmatch("[a-f0-9]{64}", item) for item in approved):
        raise SystemExit("Expected approved host fingerprints.")
    async with serve(
        broker(approved),
        "127.0.0.1",
        8788,
        compression=None,
        max_size=65536,
        max_queue=8,
        open_timeout=8,
        close_timeout=3,
    ) as server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
