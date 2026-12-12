"""Host-configured HTTP and optional MCP operations, never destinations from chat."""

import asyncio
import json
from importlib import import_module
from urllib.parse import urlsplit

import httpx

from reflexio_agent.configuration import home


def configured():
    try:
        value = json.loads((home() / "personal-integrations.json").read_text())
    except FileNotFoundError:
        return {}
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def endpoint(key):
    try:
        spec = configured()[key]
        url = spec["url"]
        address = urlsplit(url)
        tool = spec.get("tool")
        if (
            not address.hostname
            or address.username is not None
            or address.query
            or address.fragment
            or not url.isascii()
            or not url.isprintable()
            or "\\" in url
            or not (
                address.scheme == "https"
                or (address.scheme == "http" and address.hostname in ("127.0.0.1", "::1"))
            )
            or (
                tool is not None
                and (not isinstance(tool, str) or not tool or not tool.isprintable())
            )
        ):
            raise ValueError
        return url, tool
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("Check the personal integration URL and tool name.") from None


async def mcp_call(url, tool, inputs):
    transport = import_module("mcp.client.streamable_http").streamable_http_client
    session = import_module("mcp").ClientSession
    async with asyncio.timeout(30), httpx.AsyncClient(trust_env=False) as client:
        async with (
            transport(url, http_client=client) as (read, write, _),
            session(read, write) as channel,
        ):
            await channel.initialize()
            response = await channel.call_tool(tool, inputs)
            if response.isError:
                raise ValueError
            return "\n".join(part.text for part in response.content if part.type == "text")


def execute(url, tool, text):
    inputs = {"text": text} if text else {}
    try:
        if tool:
            data = asyncio.run(mcp_call(url, tool, inputs)).encode()
        else:
            with httpx.stream(
                "POST" if text else "GET", url, json=inputs or None, trust_env=False, timeout=15
            ) as response:
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_bytes(chunk_size=8193):
                    data.extend(chunk)
                    if len(data) > 8192:
                        break
    except ImportError:
        raise ValueError("Install the integrations extra to use MCP.") from None
    except Exception:
        raise ValueError("Integration failed. Verify any change before retrying.") from None
    if not data or len(data) > 8192:
        raise ValueError("Expected a text result up to 8 KiB. Verify any change before retrying.")
    return {"output": data.decode(errors="replace")}
