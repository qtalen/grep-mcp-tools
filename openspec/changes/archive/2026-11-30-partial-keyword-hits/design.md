# Design

## Context

动机见 proposal.md「Why」；要求见 specs/tool-search/spec.md。

现状（`src/grep_mcp_tools/search.py`）：

- AND=0 时进入 OR 兜底循环，对每个索引行只算"这个工具命中了几个关键词"（`matched`，用于排序与样品），没有"每个关键词命中了几个工具"。
- `_render_partial` 拼一行 header，以 `sorted by match count (best first):` 结尾（冒号引出列表），随后空行接工具条目；含补充层时 header 另报 `plus N loose fragment match(es)`。
- `SearchResponse.total_matches` 与调用日志 `outcome.hits` 取整串 OR 命中总数；`server.py` 的 `_search_fields` 只把 `kind` / `total_matches` / `targets` 送进结构化日志字段，`response.text` 原样整段入日志、不解析。
- 既有测试锁的是 header 首句（`startswith("Partial match: no tool matched all keywords [...].")`）、子串 `"Showing 10 of 15"`、`"sorted by match count (best first)"`、`"loose fragment"`；没有测试锁 header 行末尾的冒号。
- 仓库里有三处行级解析器会碰到 partial 响应文本：`tests/e2e/test_b_search.py` 的 `_TARGET_LINE`（行首锚定的 target 正则）、`tests/unit/test_search_split_recall.py` 与 e2e 的 `endswith("[loose]")` 逐行过滤、`tests/agent/judge.py` 的行首 `target - ` / `target [` 前缀匹配。

## Goals / Non-Goals

**Goals:**

- 模型在 partial 响应里直接看到每个关键词的整串命中数，零命中词一眼可辨。
- 对 AND 判定、阈值、排序、拆词补充层、样品上限零改动；纯增量。
- 既有断言不改一字。

**Non-Goals:**

- 不给零命中词写"换词"之类的建议（代理不替模型做取舍）。
- 不改 `matches` 等其他分支的文案。
- 不给调用日志 `outcome` 加字段（D-32 不动；需要时另议）。
- 不调阈值、样品数、OR 排序。

## Decisions

**D1. 文案形态：header 末尾冒号改句号，另起一行 `Keyword hits: k=n, ...`，再空行接条目。**

```
Partial match: no tool matched all keywords [基金, 档案]. Showing 10 of 35 tools matching at least one keyword, sorted by match count (best first).
Keyword hits: 基金=35, 档案=0

<tool entries unchanged>
```

- 否决"括号内联进 header"：会打断三处 `startswith` 断言，且 header 行过长。
- 否决"放响应末尾当脚注"：partial 响应 4~6k 字符，模型对尾部注意力弱，等于白加。
- 冒号改句号是因为 header 不再直接引出列表；该行自身不加尾冒号，靠空行分段。

**D2. partial 必出该行，不做条件分支。** 仅补充层命中时 header 已说 "Showing 0 of 0"，该行全 0 与之重复，但代价只是 ~20 字符；一条规则没有分支，测试与规格都更简单。

**D3. 计数在同一次 OR 循环里累计，口径与整串判定完全一致。** 不另扫索引、不复用片段命中：

```python
keyword_hits = dict.fromkeys(normalized, 0)   # normalized 已去重、有序 -> 顺序同 header
for tool, line in folded:
    matched = 0
    for k in normalized:
        if k in line:
            matched += 1
            keyword_hits[k] += 1
    if matched:
        scored.append((matched, tool))
```

`dict.fromkeys` 保持插入顺序，天然与 header 的 `[{', '.join(keywords)}]` 同序。`_render_partial` 增参 `keyword_hits`，唯一调用点在 `search()`。

**D4. 关键词按归一化后形式列出。** 与 header 列表同源：`_normalize_keywords` 已 strip、casefold、去重，所以 `["Fund", "fund "]` 只列 `fund`。

**D5. `SearchResponse` / 调用日志结构化字段不变。** 命中数只进响应文本；`total_matches` 与 `outcome.hits` 仍是整串 OR 总数，日志跨批可比。

**D6. 不在每条工具条目上标注它命中了哪个词。** 单词噪声场景下逐关键词计数已足以反推每条是谁拉进来的，而逐条标注要每条各标一次、最多重复 10 次；模型需要的是"该换哪个词"，不是逐条归因。

## Risks / Trade-offs

- [header 末尾字符由 `:` 变 `.`、新增一行] → 三处行级解析器均按行首 target / 行尾 `[loose]` 锚定：新行以 `Keyword hits: ` 开头、不以 `[loose]` 结尾，三处都不触发；既有断言不受影响。
- [仅补充层场景信息重复] → 接受（D2），+~20 字符。
- [单关键词 partial 必为 0] → 单个关键词 AND=OR，进 partial 只可能是整串 0 靠片段补充；该行显示 `k=0` 是正确的（告诉模型这个词整串不在索引里）。
- [规格 requirement 描述长度] → 控制在 500 字符内（`openspec validate --strict` 校验线）。
- [真实效果未受控验证] → 本改只能用历史查询重放验证数字正确；"模型是否因此少搜一轮"留给下一次真实客户端日志复盘（看 `["基金","档案"]` 这类撞坑重搜是否消失）。

## Migration Plan

纯增量，无配置、无迁移；回滚即 revert 这一处提交。
