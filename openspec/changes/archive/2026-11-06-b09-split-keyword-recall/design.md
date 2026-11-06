# Design

## Context

- 现状读路径（`src/grep_mcp_tools/search.py:166-201`）：`search()` 先按整串 AND 判定；AND>0 返回 `matches` 或 `over_threshold`；AND=0 时整串 OR → `partial`（按命中词数降序，取 `fallback_sample_size`）；整串 OR=0 → `signpost`。
- 匹配域为索引行原始 JSON 整行、大小写不敏感子串（D-22）；排序定死（D-04）。
- 真实日志证据：`call_log.jsonl` seq=88 `["概念板块","成分股"]` → `partial` 仅 1 条 ETF 工具；`tools_index/market-cmapi00073260.jsonl:72` 目标 `list_concept_hold_fund` 描述含"概念"不含"板块"；拆 "概念" 命中 3 工具（含目标）。
- 约束：三工具签名、settings 键表、调用日志格式、stdout 零污染、匹配域、AND/阈值/超量拒绝/路标文案结构均不变；零三方依赖（黄金律 5）。
- 并发约束：B08 正在同文件改 `_render_params`（参数描述渲染）；本批只改 AND=0 搜索分支与 partial 渲染，避开 `_render_params`。

## Goals / Non-Goals

**Goals:**

- AND=0 时让"关键词拆片段后能命中"的工具进入批次，修复中文复合词召回缺口。
- 行为确定：拆词、补充池成员、排序全部为纯函数，同一输入跨轮同输出。
- 对既有分支零影响：`matches` / `over_threshold` / 空关键词 / `signpost` 条件不变（后者仅收紧为"整串与片段皆空"）。

**Non-Goals:**

- 不改 `matches`（AND>0）分支——入口型工具（名称→代码翻译器）因措辞无交集被 AND 排除的盲区不在本批（roadmap 开放项）。
- 不引词典分词、BM25、向量检索（D-11 / 黄金律 5）。
- 不改参数描述渲染（B08 范围）。
- 不改日志字段与 `kind` 词表（D-32）。

## Decisions

### D1 拆词规则：CJK/ASCII 连续段 + 2-gram / 边界切分

`_split_keyword(keyword) -> tuple[str, ...]`：

1. 先按 CJK/ASCII 连续段切分（CJK 判定 `U+4E00–U+9FFF`，ASCII 判定 `A-Za-z0-9`）。
2. CJK 段长度 ≥3：2-gram 滑窗（"概念板块" → 概念/念板/板块）；长度 ≤2 不拆。
3. ASCII 段：按非字母数字边界（空格/`_`/`-`/`.`/`/`）拆段；段内按 camelCase 边界再拆（小写或数字→大写，如 `fundCode`→fund/Code、`sha256Hash`→sha256/Hash）；片段长度 ≥2。
4. 全部关键词的片段合并去重为集合；单字符片段丢弃。
5. CJK/ASCII 之外的字符（emoji、标点、符号）仅作段边界，不生成片段（emoji 关键词不产生片段，测试按此 oracle）。

- 备选否决：整串含中英混合时不切段（"概念board" 空转，违背"都跑"意图）；词典分词（依赖与版本锁定）；纯 n-gram 全串滑窗（英文被拆碎、噪音高）。

### D2 补充池与排序

- 补充池 = `片段命中 ∧ 不在整串 OR 命中全集（非样品）`。整串全集先算、再取样品、再从补充池排除——防被样品裁掉的整串命中以 `[loose]` 身份回流挤占配额。
- 整串池按现状排序（命中词数降序，同分 server+line_no）；补充池按（命中片段数降序，server+line_no）。
- 两池合计 ≤ `fallback_sample_size`；整串命中数 ≥ 上限时补充层自然为 0 条（设计内行为，非 bug）。
- `total_matches` / `outcome.hits` 维持整串 OR 命中总数（D-32 跨批可比）；补充条数只在响应 header 另报。
- 备选否决：补充池按样品口径排除（回流挤占）；把片段命中并入 OR 计数（改变 `hits` 语义、日志不可比）。

### D3 渲染与分标记

- 补充条目标题行尾追加 ` [loose]`（与 `[destructive]` 同位：target 之后、行尾）；target 串不含标记，保持可复制。
- 实现最小侵入：`_render_tool(tool, loose=False)` 增加关键字参数，或渲染前包装；不改 `_render_params`（B08 区域）。
- partial header 保留既有前缀与"Showing X of Y"；**仅当 K>0 时**追加补充条数说明（如 `(+K loose fragment matches)`）——K=0 时文案与现状完全一致，避免既有 partial 断言无谓翻转。

### D4 搜索流程

```
AND 集 > 0 → matches / over_threshold（现状，不变）
AND=0:
  整串 OR 池 = [tool for tool, line in folded if any(k in line for k in keywords)]
  补充池 = [片段命中 ∧ not in 整串池全集]
  if 整串池 or 补充池: partial（整串样品 + 补充样品，标注 [loose]）
  else: signpost（现状）
```

- 双零路标的触发条件收紧为"整串池与补充池皆空"；文案与结构不变。

### D5 性能

- 拆词为 O(关键词长度)；片段子串匹配复用已 casefold 的整行，复杂度与现有 OR 扫描同阶。1000+ 工具预算 200ms 不受实质影响（B03 已有冒烟断言）。

## Risks / Trade-offs

- [有效 2-gram 命中弱相关工具，补充池变大] → 封顶 + `[loose]` 标注 + 整串优先；102 工具 31 查询重放实测：目标查询补充 6 条（概念×3 + 板块×2 + 成分×1），响应中补充条目最大 10 条（打满上限）、showing 均值 ≈1.7、9/31 查询非零（封顶前候选池均值 ≈9，靠上限压制），可接受。
- [2-gram 垃圾片段（"念板"）] → 实测 0 命中，无害。
- [整串命中满额时拆词层静默失效] → 设计内边界，写进批次文档与测试。
- [英文缩写/中文混排边界误拆] → CJK/ASCII 连续段切分给出确定规则；测试覆盖混合串。
- [既有乱词用例从 signpost 翻转为 partial] → `tests/e2e/test_b_search.py::test_regex_metacharacters_treated_as_literals` 的 `["region_.*"]`、`["(leave"]` 会因片段 `region`/`leave` 命中而翻转；**修法是换无片段命中的乱词（如 `["zzz.*"]`）保住"正则元字符按字面"的测试本意**，不得把断言改成 partial。
- [既有 partial header 断言需翻新] → 仅 K>0 时追加后缀；K=0 文案不变。TDD 先跑全量确认影响面。

## Migration

无数据迁移；索引格式、config、日志格式不变。

## Test Strategy

- TDD：先写失败单测（拆词规则、补充池成员资格、排序、封顶、loose 标记、双零边界），再实现。
- 真实语料重放：`call_log.jsonl` 31 个去重查询新旧对照——本 case 目标 `list_concept_hold_fund` 必须进池；其余查询整串返回不丢、不乱序；统计补充池规模。**并报 2 个设计内 kind 翻转**：`["基金档案"]`、`["证券档案", "公司资料"]` 原为 signpost（整串 0 命中），拆词后片段池打满上限 → partial；这是 D-36 的预期行为，不是回归。
- E2E：B 区新增中文复合词夹具用例，断言 `[loose]` 与顺序。
- 全量回归：`uv run pytest`、`uv run pytest tests/e2e -n 4`（≤150s，D-28）、`openspec validate b09-split-keyword-recall --strict`。
