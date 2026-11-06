# Proposal

## Why

真实客户端日志（`call_log.jsonl`，2026-11-06 17:30 会话）暴露中文复合词召回缺口：`search_mcp_tool(["概念板块", "成分股"])` 因"概念板块"四字在索引中没有连串（文本里只有"概念"和"板块"）而 AND=0、OR 仅命中 ETF 工具，目标 `list_concept_hold_fund`（描述含"概念"不含"板块"）整场未被召回，模型绕道行业工具完成任务。无分隔符中文里，模型习惯给出的复合词与索引措辞只要不完全一致就 `retrieval_miss`——这是结构性风险而非孤例。

## What Changes

- AND=0 分支在整串 OR 样品之后追加**拆词片段补充层**：关键词按 CJK/ASCII 连续段切分后拆片段（CJK ≥3 字 2-gram 滑窗；ASCII 按非字母数字与 camelCase 边界拆；片段 ≥2 字符、跨关键词合并去重），片段按大小写不敏感子串匹配索引行。
- 补充条目行尾标注 `[loose]`（不进入 target 串）；整串命中池恒在前且排序不变；补充池 = 片段命中 ∧ 不在整串 OR 命中全集；两池合计 ≤ `settings.fallback_sample_size`。
- 补充池排序定死：命中片段数降序，同分按（服务文件名, 行号）。整串与片段皆空才进路标；响应 `kind` 仍为 `partial`，`total_matches` / 调用日志 `outcome.hits` 维持整串命中总数口径。
- `over_threshold`、`matches`（AND>0）、空关键词、结果渲染格式（参数描述）均不变。

## Capabilities

### New Capabilities

（无）

### Modified Capabilities

- `tool-search`: OR 兜底要求扩展为"整串 OR + 拆词片段补充"（补充池定义、`[loose]` 标注、两池封顶、补充池确定性排序、`total_matches` 口径）；双零路标要求收紧为"整串与片段皆空"才触发。

## Impact

- 代码：`src/grep_mcp_tools/search.py`（新增拆词纯函数、AND=0 分支补充池、partial 渲染标注）。
- 测试：`tests/unit/test_search_presentation.py`（或新增拆词单测文件）、`tests/e2e/test_b_search.py`（部分 partial 断言与新增中文复合词用例）；真实语料重放（`call_log.jsonl` 31 个去重查询）作为验收证据。
- 契约：三工具签名、settings 键表、`_status.json`、stdout、调用日志格式均不变；匹配域（整行 JSON）与 AND/阈值/超量拒绝语义不变。
- 依赖：零三方依赖（黄金律 5）；不使用 BM25/向量/词典分词。
