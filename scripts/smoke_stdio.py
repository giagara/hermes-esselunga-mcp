"""Smoke test: spawn the stdio server, run initialize + tools/list, print tool names.

No network: the server is lazy and nothing calls Esselunga during initialize/list.
Usage: .venv/bin/python scripts/smoke_stdio.py
"""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EXPECTED = {
    "search_products",
    "list_offers",
    "get_product",
    "get_cart",
    "set_cart_quantity",
    "remove_from_cart",
}


def _server_command() -> str:
    candidate = Path(sys.executable).with_name("esselunga-mcp")
    if candidate.exists():
        return str(candidate)
    found = shutil.which("esselunga-mcp")
    if not found:
        raise SystemExit("esselunga-mcp console script not found (pip install -e .)")
    return found


async def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        params = StdioServerParameters(
            command=_server_command(),
            env={
                "PATH": os.environ.get("PATH", ""),
                "ESSELUNGA_SESSION_FILE": str(Path(tmp) / "no-session.json"),
                "ESSELUNGA_NAVIGATION": "drive",
            },
            cwd=tmp,
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                print(f"server: {init.serverInfo.name} (protocol {init.protocolVersion})")
                tools = await session.list_tools()
                names = [t.name for t in tools.tools]
                for name in names:
                    print(f"  - {name}")
    if set(names) != EXPECTED:
        print(f"UNEXPECTED tool set: {sorted(names)}", file=sys.stderr)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
