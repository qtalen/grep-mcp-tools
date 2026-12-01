# Spec Delta

## ADDED Requirements

### Requirement: 离线回放基础契约

仓库内离线脚本 `tools/feedback_replay.py` SHALL 读取一个或多个 `call_log.jsonl`，输出轮次卡片与汇总：默认写 stdout，提供 `--out DIR` 时写 `DIR/rounds.md` 与 `DIR/summary.md`。脚本 MUST 纯读日志、不启动代理、不修改日志，且 MUST NOT 进入 wheel/sdist。

#### Scenario: 默认输出到 stdout

- **WHEN** 运行 `tools/feedback_replay.py call_log.jsonl`
- **THEN** stdout 出现轮次卡片与汇总，日志文件不被修改

#### Scenario: 输出到目录

- **WHEN** 运行时提供 `--out report/`
- **THEN** 生成 `report/rounds.md` 与 `report/summary.md`

#### Scenario: 不进安装包

- **WHEN** 构建 wheel 与 sdist
- **THEN** 两个产物都不含 `tools/feedback_replay.py`

### Requirement: 人工修正旁挂键

`call_log.annotations.jsonl` SHALL 以 `(instance, seq)` 为键定位卡片：`instance` 取对应 `call` 记录的字段，`seq` 为报告或首条被计入调用的 seq。无 `instance` 的旧记录，回放 SHALL 按所有输入文件按读取顺序拼接后第 N 个无 `instance` 的 `startup` 编 `legacy:N`（1 起；首个 `startup` 之前的记录为 `legacy:0`），并允许 `{"instance": "legacy:N", "seq": ...}` 命中。`legacy:N` MUST NOT 显示在卡片标题上，以保证旧日志回放输出不变。注解行仍用旧 `startup_seq` 键且无 `instance` 时，回放 MUST 输出一行 stderr 提示，MUST NOT 静默丢弃。

#### Scenario: 新记录按实例号命中

- **WHEN** 注解行写 `{"instance": "12345-20261201T141448-a1b2c3", "seq": 3, "note": "..."}`，对应 call 记录带同一 `instance` 与 seq
- **THEN** 该注解合并到对应卡片，汇总分别计数模型原报与人工修正

#### Scenario: 旧记录按 legacy 号命中

- **WHEN** 旧日志无 `instance`，注解行写 `{"instance": "legacy:1", "seq": 3, ...}`
- **THEN** 注解合并到所有输入文件拼接后第一个无 `instance` 的 `startup` 所开分组的对应卡片

#### Scenario: legacy 号不显示

- **WHEN** 回放旧格式日志
- **THEN** 卡片标题不含 `legacy:N`，输出与改动前逐字一致

#### Scenario: 旧键提示

- **WHEN** 注解行只有 `{"startup_seq": 0, "seq": 3, ...}` 而没有 `instance`
- **THEN** 回放向 stderr 输出一行提示，说明该键已改为 `instance`（旧日志用 `legacy:N`），且不应用该注解（不自动映射到 `legacy:N`）

### Requirement: 回放按实例分组与并发标记

回放 SHALL 优先按记录的 `instance` 分组（多进程行交错时仍正确归组），无 `instance` 的记录 SHALL 回退到 `startup` 分界分组；跨实例卡片 SHALL 按实例在拼接输入中首次出现的顺序输出。分组后的切轮逻辑 MUST 保持不变。带 `instance` 的卡片标题 SHALL 显示该实例号；`legacy:N` MUST NOT 显示在卡片标题上。任一调用（含报告记录自身的 `concurrent`）为 `true` 时，卡片 SHALL 标「可疑交错」，汇总 SHALL 计 `suspect_interleave` 卡片数（reported / unreported / orphan / invalid 均可标，仅计数 >0 时渲染）；该标记 MUST NOT 改变轮次切分或报告链接。

#### Scenario: 新日志行交错仍按实例归组

- **WHEN** 两个 `instance` 的 startup/call 记录在同一文件里交错出现
- **THEN** 回放按 `instance` 把各自的调用归入各自分组，不按文件相邻关系误并；卡片按实例首次出现顺序输出

#### Scenario: 新旧混合文件

- **WHEN** 同一文件先有旧格式记录（无 `instance`），后有带 `instance` 的新记录
- **THEN** 旧段按 `startup` 分界成组、新段按实例号成组，两类都能正确成卡

#### Scenario: 旧日志回退分组

- **WHEN** 日志记录都没有 `instance`
- **THEN** 回放按 `startup` 分界分组，切轮结果与 B10 一致

#### Scenario: 新记录卡片显示实例号

- **WHEN** 卡片所属记录带 `instance`
- **THEN** 卡片标题显示该实例号

#### Scenario: 报告记录自身并发也标记

- **WHEN** 报告到达时仍有 invoke 在飞，报告记录的 `concurrent=true`
- **THEN** 该报告所属卡片标「可疑交错」，即使该在飞 invoke 不在本轮窗口内

#### Scenario: 并发轮标可疑交错

- **WHEN** 某轮内至少一条 call 记录 `concurrent=true`
- **THEN** 该轮卡片标「可疑交错」，汇总的 `suspect_interleave` 计数加一，轮次边界不变

#### Scenario: 无并发不渲染标记

- **WHEN** 所有 call 与报告记录的 `concurrent` 均为 false 或字段缺失
- **THEN** 卡片不带「可疑交错」标记，汇总不出现 `suspect_interleave` 行
