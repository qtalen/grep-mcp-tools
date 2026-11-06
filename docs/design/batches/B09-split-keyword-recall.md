# B09 split-keyword-recall —— 读路径拆词召回补充

> 状态：✅ 已归档 2026-11-06（OpenSpec change：`openspec/changes/archive/2026-11-06-b09-split-keyword-recall/`；主 specs 同步 `tool-search` 拆词补充层）
> 形态：功能批

## 背景（真实客户端日志证据）

2026-11-06 17:30 会话（`call_log.jsonl`）暴露中文复合词召回缺口：

- `search_mcp_tool(["概念板块", "成分股"])`（seq=88）→ AND=0、OR 仅命中 ETF 工具，`partial` 只返回 1 条 `list_etf_constituent_stks`；目标 `list_concept_hold_fund`（索引第 72 行，title「概念持仓的基金列表」，描述只有"概念"没有"板块"）**整场从未被召回**。
- 模型换词重搜 `[行业, 基金, 持仓]`、`[行业, 代码]`、`[板块]` 三次均未触达概念方向，最终绕道行业工具（`list_industries` + `list_industry_hold_fund`）完成任务。
- 机理：匹配单位是**整串关键词**（`k in line`）。无分隔符中文复合词"概念板块"在索引文本中没有连续四字串；拆词后"概念"可命中 3 个工具（含目标）。这不是孤例——日志中"基金代码"、"股票基本信息"等复合词只是靠描述恰好有同款连串而侥幸命中，措辞稍有出入即 `retrieval_miss`。
- 日志重放（31 个去重查询）：`search` 入口工具 26 个查询不出现——那是 `matches` 分支（AND 命中）的排他性问题，**不在本批范围**（见边界）。

## 验收画面

```
Partial match: no tool matched all keywords [概念板块, 成分股]. Showing 1 of 1 tools
matching at least one keyword (+2 loose fragment matches), sorted by match count (best first):

market-cmapi00073260__list_etf_constituent_stks - 通过ETF基金代码和日期范围...
  params:
  - fundCode (string, optional) - 基金代码...

market-cmapi00073260__list_concept_hold_fund - 通过概念代码查询持有该概念的基金列表... [loose]
  params:
  - conceptCode (string, optional) - 概念代码...
```

（以上为**格式示意，非重放预测**：真实 102 工具索引重放时"板块"还会命中 2 个弱相关工具，补充池条数以实测为准。）

- **拆词规则**（纯函数、零依赖）：
  - 先按 **CJK/ASCII 连续段**切分（CJK 判定 U+4E00–U+9FFF）；中英混合串各段套各自规则，不会整串空转。
  - CJK 段长度 ≥3：2-gram 滑窗（"概念板块" → 概念/念板/板块）；长度 ≤2 不拆。
  - ASCII 段：按非字母数字边界（空格/`_`/`-`/`.`/`/`）拆段，段内再按 camelCase 边界拆（小写或数字→大写）；片段长度 ≥2。
  - 全部关键词的片段**合并去重为集合**，单字符片段丢弃；命中片段数按该集合计。
- **匹配**：片段按大小写不敏感子串匹配索引行（与整串层同语义，"真·grep"粒度细化）。
- **排序与样品**：整串命中池排序完全不变、恒在前；**补充池 = 片段命中 ∧ 不在整串 OR 命中全集（不是"样品"）**，追加在后，按（命中片段数降序，服务文件名, 行号）；两池合计 ≤ `fallback_sample_size`（默认 10）。**已知边界**：整串命中数 ≥ 该上限时补充层为 0 条（整串已给足候选，属设计内行为）。
- **标注**：补充条目行尾 `[loose]`（不拼入 target，target 保持可复制）；header 说明精确/宽松条数。`total_matches` 与调用日志 `outcome.hits` 维持整串 OR 命中总数口径（跨批可比），补充条数只在响应文本另报。
- **分支**：`kind` 仍为 `partial`（D-32 词表不变）；整串与片段皆空才走 `signpost`；`over_threshold` 仍只按 AND 整串命中数判定（片段不算）。
- **确定性**：拆分与排序均为纯函数；同一输入跨轮同输出，不依赖外部词典或统计量。

## 边界

- 不改 AND 判定、阈值、排序定死、路标文案结构、参数渲染格式。
- **不改 `matches` 分支**（AND>0）：入口型工具（名称→代码翻译器）因措辞与关键词无交集被 AND 排除的盲区不在本批；待真实客户端新日志评估是否另立批次（已记 roadmap 开放项）。
- 不引词典分词（jieba 等）或任何三方依赖（黄金律 5）；不做语义/向量检索（D-11）。
- 只对关键词（查询侧）拆片段，索引行原文与匹配域不变（D-22）。
- 不改三工具签名、settings 键表、`_status.json`、stdout、调用日志格式。

## 实施要点

- **搜索语义机**（`src/grep_mcp_tools/search.py`）：新增 `_split_keyword(keyword) -> tuple[str, ...]` 纯函数；AND=0 分支在整串 OR 池后计算补充池并合并，响应需要区分宽松条目（`[loose]` 标注随渲染走，`SearchResponse` 最小侵入地携带标记或渲染参数）。
- **测试义务**（TDD，先写失败单测）：
  - 拆分：CJK 3/4/5 字、2 字不拆、单字丢弃、中英混合（"概念board"→概念 + board，CJK/ASCII 连续段切分）、camelCase/`snake_case`/空格/连字符、emoji、跨关键词片段合并去重、CJK 范围边界（U+4E00/U+9FFF 内外的字符判定）。
  - 匹配与排序：整串池恒在前、补充池片段数降序、同分位置序、两池合计不超样品上限、**整串命中全集（含被样品裁掉的）不进补充池**、整串池满额时补充层为 0 条。
  - 分支与口径：双零仍 signpost、kind 恒为 partial、over_threshold 不受片段影响、`total_matches`/`outcome.hits` 保持整串命中总数、header 另报补充条数。
  - 真实语料重放（验收证据）：`call_log.jsonl` 31 个去重查询新旧对照——`[概念板块, 成分股]` 必须召回 `list_concept_hold_fund`；其余查询原返回不丢、整串部分不乱序；补充量受控。
- **E2E**：B 区新增中文复合词用例（夹具工具描述只含词根、关键词为复合词），断言目标进 `partial` 且带 `[loose]`。
- **文档回写**：architecture 读路径/匹配语义/召回口径、decisions D-36、roadmap 登记与指针。

## 依赖与关联

- 前置批次：B02（读路径）；B08 须先完成（同文件 `search.py` 实施中，避免工作区纠缠）。
- 关联决策：D-03（AND 优先）、D-04（OR 兜底）、D-22（匹配域）、D-30（召回口径）、D-32（日志词表）、D-36（本批新增）。
- 与 B05 的关系：插在 B05 发布前（真实客户端可用性缺口）。

## 记录

- 2026-11-06 落盘：用户以真实客户端日志指出 `[概念板块, 成分股]` 搜不到 `list_concept_hold_fund`；讨论确认拆词层须挂 `partial`（AND=0）而非仅双零路径；用户裁定先修参数可见性（B08）与本批拆词召回。新增 D-36，登记 B09（功能批，插在 B05 前）。
- 2026-11-06 归档：`_split_keyword`/`_split_camel_segment`/`_split_keywords` + AND=0 补充池落地；整串池恒前、补充池按命中片段数降序、两池合计 ≤ `fallback_sample_size`、`[loose]` 行尾不进 target、`total_matches`/`outcome.hits` 维持整串口径。验证：单测 24 例、E2E 夹具 `cjk_concept.py` + 3 例、真实 31 查询重放（目标召回、补充池 showing 均值 ≈1.7/最大 10、2 个设计内 signpost→partial 翻转）、e2e `-n 4` 144.18s、`validate --specs --strict` 8/8。审核无第一层问题；第二层口径（camelCase 数字边界、重放统计）与测试补强（CJK 端点、5 字、确定性）已修。
