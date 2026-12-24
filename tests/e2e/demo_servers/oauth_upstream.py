"""B14 e2e 假 OAuth 上游进程：OAuth + 静态 Authorization 两类 MCP 端点。"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp.server import MCPServer

from tests.unit._oauth_server import FakeOAuthServer


def build_mcp() -> MCPServer:
    mcp = MCPServer("fake-oauth-upstream")

    @mcp.tool()
    def ping() -> str:
        """Ping the fake OAuth upstream and return pong."""
        return "pong"

    @mcp.tool()
    def echo(text: str) -> str:
        """Echo the given text back from the fake OAuth upstream."""
        return f"echo:{text}"

    return mcp


async def main(port: int) -> None:
    srv = FakeOAuthServer(port=port)
    srv.mcp = build_mcp()
    await srv.start()
    try:
        await asyncio.Event().wait()
    finally:
        await srv.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    try:
        asyncio.run(main(args.port))
    except KeyboardInterrupt:
        pass
