"""Download a pinned runtime, checking the review even while the network is idle."""

import asyncio
import hashlib

import httpx


def download(archive, url, size, expected, label, progress):
    stage = f"Downloading {label}"

    received = 0

    async def transfer():
        nonlocal received
        digest = hashlib.sha256()
        async with (
            httpx.AsyncClient(timeout=45, follow_redirects=True, trust_env=False) as client,
            client.stream("GET", url) as response,
        ):
            response.raise_for_status()
            with archive.open("xb") as out:
                async for part in response.aiter_bytes(256 * 1024):
                    if out.tell() + len(part) > size:
                        break
                    out.write(part)
                    digest.update(part)
                    received = out.tell()
                else:
                    if out.tell() == size and digest.hexdigest() == expected:
                        return
        raise ValueError(f"The {label} download could not be verified. Try again.")

    async def monitor():
        progress(stage, 0, size)
        job = asyncio.create_task(transfer())
        # asyncio.run cancels and joins pending tasks on failure before the
        # caller can clean up its private staging directory or start again.
        while not job.done():
            await asyncio.wait([job], timeout=0.2)
            if not job.done():
                progress(stage, received, size)
        await job

    asyncio.run(monitor())
