"""cjk_concept — stdio demo upstream for B09 拆词召回补充（D-36）。

Three tools whose Chinese descriptions only carry word roots:
- ``list_concept_hold_fund``: 概念 (no 板块)
- ``list_etf_constituent_stks``: 成分股
- ``list_stock_board``: 板块

Query "概念板块" cannot match the whole compound literally; the fragment
补充层 must recover ``list_concept_hold_fund`` / ``list_stock_board`` with
``[loose]`` markers. ``成分股`` stays an exact-keyword hit on the ETF tool.
"""

from __future__ import annotations

from mcp.server import MCPServer

mcp = MCPServer("cjk_concept")


@mcp.tool()
def list_concept_hold_fund(concept_code: str = "") -> str:
    """通过概念代码查询持有该概念的基金列表，返回基金代码、名称与概念持有比例。"""
    return "concept holdings"


@mcp.tool()
def list_etf_constituent_stks(fund_code: str = "") -> str:
    """查询 ETF 申购赎回清单中的成分股代码、名称与市值占比。"""
    return "etf constituents"


@mcp.tool()
def list_stock_board(stock_code: str = "") -> str:
    """查询股票所属上市板块与板块名称。"""
    return "stock board"


if __name__ == "__main__":
    mcp.run(transport="stdio")
