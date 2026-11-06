"""itops_protocol — stdio demo upstream raising a JSON-RPC protocol error.

独立于共享 ``itops.py``（其 12 个工具被多处断言锁死）：只定义 1 个工具，
抛带 ``data`` 的 ``MCPError``，用于验证下游协议的错误富化。
"""

from __future__ import annotations

from mcp import MCPError
from mcp.server import MCPServer

mcp = MCPServer("itops_protocol")


@mcp.tool()
def protocol_boom() -> str:
    """Intentionally raise a JSON-RPC protocol error."""
    raise MCPError(
        -32603,
        "Server returned an error response",
        {"httpStatus": 502, "hint": "transient"},
    )


if __name__ == "__main__":
    mcp.run(transport="stdio")
