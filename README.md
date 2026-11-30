# grep-mcp-tools

一个「代理层」MCP 服务：把上游一堆 MCP 服务的上百个工具收进本地索引，对下游 agent 只暴露 **3 个工具**——按关键词搜索、按 target 调用、查看服务健康。

它的目标是治一个很具体的问题：**MCP 工具定义常驻上下文造成的 token 爆炸**。企业内部挂十几个 MCP 服务、几百个工具时，工具定义本身可能吃掉 2 万~6 万 token；而这个代理常驻只占约 700 token，需要什么能力时再「搜出来」。

```text
下游 agent                     本代理                        上游 MCP 服务
┌──────────┐   3 个工具   ┌─────────────────┐   握手/索引   ┌──────────────┐
│ Claude / │ ───────────> │ search_mcp_tool │ ───────────> │ hr           │
│ Cherry / │              │ invoke_this_tool│   透传调用   │ itops (HTTP) │
│ LangChain│ <─────────── │ check_mcp_status│ <─────────── │ docs (SSE)   │
└──────────┘              └─────────────────┘              └──────────────┘
                                   │
                                   ├─ tools_index/<服务名>.jsonl   明文索引，一行一工具
                                   ├─ tools_index/_status.json     健康快照
                                   └─ call_log.jsonl               可选调用日志（默认关）
```

工作方式一句话：**启动时连上所有上游，把工具定义落成明文 JSONL；agent 用关键词 grep 索引，拿到 `服务__工具` 的 target 后原样透传调用。**

---

## 目录

- [快速开始](#快速开始)
- [在 MCP 宿主里挂载](#在-mcp-宿主里挂载)
- [三个工具怎么用](#三个工具怎么用)
- [config.json 参考](#configjson-参考)
- [运行产物](#运行产物)
- [命令行](#命令行)
- [项目目录结构](#项目目录结构)
- [开发与测试](#开发与测试)
- [已知边界](#已知边界)
- [设计文档](#设计文档)

---

## 快速开始

### 1. 安装

需要 **Python 3.11+** 和 [uv](https://docs.astral.sh/uv/)。当前 PyPI 包尚未发布（见批次 B05），所以从本机目录安装。

先拿到源码（已经在本地的话跳过）：

```bash
git clone <repo-url> grep-mcp-tools
cd grep-mcp-tools
```

此时有三种用法，按需选一种。

> 下文用 `/path/to/...` 表示路径占位符，请换成你的真实绝对路径。Windows 上写成 `C:/Users/you/...` 即可（正斜杠在 PowerShell / cmd 与 uv 中都可用，也避免了反斜杠转义）。

#### 方式 A：不安装，直接从源码目录运行

适合临时试用或开发调试：

```bash
cd /path/to/grep-mcp-tools
uv sync
uv run grep-mcp-tools --config /path/to/config.json
```

在任意目录也可以运行（不用先 `cd`）：

```bash
uv run --directory /path/to/grep-mcp-tools grep-mcp-tools --config /path/to/config.json
```

#### 方式 B：全局安装（开发模式，`--editable`）

把本机目录「链接」成全局命令，**改源码后不用重装，下一次调用直接生效**。适合自己维护/改代码：

```bash
uv tool install --editable /path/to/grep-mcp-tools
```

也可以先进入项目目录再用 `.`：

```bash
cd /path/to/grep-mcp-tools
uv tool install --editable .
```

注意：

- 目录必须指向含 `pyproject.toml` 的项目根目录。
- 不需要先 `uv sync`；`uv tool install` 会为这个工具单独建一个隔离环境并装好运行依赖（不会污染项目的 `.venv`，也不会安装 dev 依赖）。
- **editable 安装依赖源码目录**：目录不能删除或移动，否则命令会失效。
- 如果改了 `pyproject.toml` 里的依赖或入口点，需要重新执行一次：
  `uv tool install --force --editable /path/to/grep-mcp-tools`。

#### 方式 C：全局安装（快照模式，不带 `--editable`）

uv 会把当前目录构建成包并安装一份副本，**安装后不再依赖源码目录**。适合固定版本、部署或把目录挪走：

```bash
uv tool install /path/to/grep-mcp-tools
```

更新代码后需要重新安装（`--force` 覆盖旧版本）：

```bash
cd /path/to/grep-mcp-tools
git pull
uv tool install --force .
```

#### 确认安装结果与 PATH

```bash
# 看到 grep-mcp-tools 及版本
uv tool list

# 工具环境目录（包实际装在哪里）
uv tool dir

# 可执行文件目录（grep-mcp-tools 命令实际装在哪里）
uv tool dir --bin

# 如果命令不在 PATH 中，让 uv 帮你加入 PATH
uv tool update-shell

# 验证命令可用
grep-mcp-tools --help
```

uv 默认把可执行文件放在用户主目录下的 `.local/bin`（Windows 对应 `%USERPROFILE%\.local\bin`），但最可靠的方式是直接看 `uv tool dir --bin` 的输出。执行 `uv tool update-shell` 后需要**重开终端**；如果仍然提示找不到命令，把该目录手动加进 PATH，或直接用完整路径调用。

> `uv tool update-shell` 会把可执行文件目录写入当前用户的 PATH（具体机制因操作系统和 shell 而异）；在某些宿主的图形界面进程里（如桌面版 MCP 客户端），环境变量可能不会立即刷新，重启宿主即可。

#### 升级与卸载

| 操作 | 命令 |
|---|---|
| 更新 editable 安装的入口/依赖 | `uv tool install --force --editable /path/to/grep-mcp-tools` |
| 更新快照安装（先拉代码） | `git -C /path/to/grep-mcp-tools pull` 后 `uv tool install --force /path/to/grep-mcp-tools` |
| 查看已安装工具 | `uv tool list` |
| 卸载 | `uv tool uninstall grep-mcp-tools` |

同名工具只会保留一个：以后从 PyPI 安装正式版时，直接 `uv tool install --force grep-mcp-tools` 覆盖本机目录版本即可。

#### 可选：从本机 wheel 安装

如果目标机器没有源码目录（比如内网部署机），可以先在开发机构建 wheel，把 wheel 拷过去安装：

```bash
# 开发机
cd /path/to/grep-mcp-tools
uv build
# 产物在 dist/ 下，例如 dist/grep_mcp_tools-0.1.0-py3-none-any.whl

# 目标机器（文件名以实际构建结果为准）
uv tool install /path/to/transfer/grep_mcp_tools-0.1.0-py3-none-any.whl
```

wheel 安装同样是快照模式，不依赖源码目录。

### 2. 准备 config.json

配置格式与 Claude Code 的 `mcpServers` 同形。仓库里的 `config.example.json` 是一份真实形态的示例，最小配置如下：

```json
{
  "mcpServers": {
    "hr": {
      "command": "python",
      "args": ["/path/to/your/hr_mcp_server.py"]
    },
    "itops": {
      "type": "http",
      "url": "https://mcp.example.com/mcp",
      "headers": {
        "Authorization": "Bearer <your-token>"
      },
      "description": "IT 运维服务：资产查询、告警处理、变更单。"
    }
  },
  "settings": {
    "threshold": 30,
    "refresh_interval": 600
  }
}
```

要点：

- 服务名只能用字母、数字、`_`、`-`，且**不能包含 `__`**（双下划线是 target 命名空间分隔符）。
- `description` 是可选项，会进入 `search_mcp_tool` 的说明文本，帮 agent 判断「这个服务是干什么的」；每条按码点截断到 500 字。**这是 config 里唯一会进入提示词的字段**，不要往这里写密钥。
- `headers` / `env` 的值按字面传给上游，代理**不做 `${VAR}` 环境变量展开**；示例里的 `${DASH_API_KEY}` 只是占位符，需要手动替换成真实值。

### 3. 先验证代理本身能跑

在仓库根目录执行：

```bash
uv run grep-mcp-tools --config config.json
```

正常时 stderr 会输出一行启动摘要（stdout 是 MCP 协议通道，不会打印任何东西）：

```text
2/2 upstreams connected
```

如果某个上游连不上，代理**不会启动失败**（fail-soft），而是记为不可达并继续：

```text
1/2 upstreams connected (itops FAILED: connection refused)
```

按 `Ctrl+C` 退出。真正的使用方式是在 MCP 宿主里挂载它（下一节）。

### 4. 用仓库自带假上游做一次冒烟（可选）

不想先接真实服务的话，可以拿 `tests/e2e/demo_servers/hr.py` 当上游：

```json
{
  "mcpServers": {
    "hr": {
      "command": "uv",
      "args": [
        "run",
        "--directory", "/path/to/grep-mcp-tools",
        "python", "tests/e2e/demo_servers/hr.py"
      ]
    }
  }
}
```

这个假 HR 服务有 8 个工具（员工档案、请假、薪资），足够体验搜索和调用。

---

## 在 MCP 宿主里挂载

本代理自身是一个 **stdio MCP 服务**（v1 只支持 stdio、单客户端）。任何支持 stdio 的 MCP 宿主都能挂，方式是「让宿主启动这个命令，并通过 stdin/stdout 通信」。

### Claude Code / Claude Desktop / Cherry Studio 等

在宿主的 `mcpServers` 配置里加一项。已全局安装时：

```json
{
  "mcpServers": {
    "tool-search": {
      "command": "grep-mcp-tools",
      "args": ["--config", "/path/to/config.json"]
    }
  }
}
```

没有全局安装时，用 `uv run` 拉起：

```json
{
  "mcpServers": {
    "tool-search": {
      "command": "uv",
      "args": [
        "run",
        "--directory", "/path/to/grep-mcp-tools",
        "grep-mcp-tools",
        "--config", "/path/to/config.json"
      ]
    }
  }
}
```

注意：

- 路径**必须写绝对路径**。宿主拉起子进程时的工作目录不一定是仓库目录。
- JSON 里的路径建议统一用正斜杠 `/`；Windows 路径写成 `C:/Users/you/...` 可以避免反斜杠转义问题。
- 配置里的上游服务会被代理自行拉起（stdio 上游）或连接（HTTP/SSE 上游），宿主只需要管代理这一个进程。

### LangChain DeepAgents

DeepAgents 通过 `tools=[...]` 接收 LangChain 工具，所以核心就是：**先拿到代理的 3 个工具，再交给 `create_deep_agent`**。有两种接法，对本代理的代价差别很大。

依赖（方式一）：

```bash
uv add deepagents langchain-mcp-adapters
# 或 pip install deepagents langchain-mcp-adapters
```

#### 方式一（推荐）：`MultiServerMCPClient` + 长连接 session

`langchain-mcp-adapters` 的 `get_tools()` 默认**每次工具调用新开一个 MCP 会话**。用到本代理上，就是每次 `search_mcp_tool` / `invoke_this_tool` 都重新拉起一个代理进程、重新握手全部上游、重建索引——慢，而且搜索和调用会落在两个不同的代理进程上，后台刷新状态也丢了。

本代理是「常驻索引」型服务，正确姿势是用 `client.session()` 显式保持一条会话，让整个 agent 生命周期内只启动一个代理进程：

```python
import asyncio

from deepagents import create_deep_agent
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools

PROJECT_DIR = "/path/to/grep-mcp-tools"  # Windows 示例："C:/Users/you/grep-mcp-tools"
PROXY_CONFIG = "/path/to/config.json"   # 换成你的配置文件绝对路径

SYSTEM_PROMPT = """\
你是企业内部的助手。遇到需要外部数据或执行外部操作的任务时：
1. 先调用 search_mcp_tool，用英文领域词搜索可用工具（如 employee、leave、alert）；
2. 从搜索结果中原样复制 target，传给 invoke_this_tool；
3. 不要自己拼工具名，也不要假设某个工具存在。
搜索无结果时，看返回的服务清单，换关键词或带上服务名再搜。
"""

async def main():
    client = MultiServerMCPClient(
        {
            "tool-search": {
                "transport": "stdio",
                "command": "uv",
                "args": [
                    "run", "--directory", PROJECT_DIR,
                    "grep-mcp-tools", "--config", PROXY_CONFIG,
                ],
            }
        }
    )

    # 关键：整个 async with 期间只保持这一个代理进程
    async with client.session("tool-search") as session:
        tools = await load_mcp_tools(session)  # 只有 3 个工具

        agent = create_deep_agent(
            model="openai:gpt-5.5",  # 换成你实际使用的模型
            tools=tools,
            system_prompt=SYSTEM_PROMPT,
        )

        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": "查一下 E-1 还剩多少年假"}]},
            config={"configurable": {"thread_id": "demo-1"}},
        )
        print(result["messages"][-1].content)

if __name__ == "__main__":
    asyncio.run(main())
```

几个容易踩的点：

- **会话必须包住整个 agent 生命周期**。不要把 `agent` 带出 `async with` 之后再调用，否则工具绑定的会话已经关闭。
- 已全局安装时，把 `command` 改成 `grep-mcp-tools`，`args` 只留 `["--config", PROXY_CONFIG]`。
- 生产环境不建议用 `uv run` 拉起（每次多一层 uv 启动开销）。可以用项目虚拟环境里的解释器：
  `command: "/path/to/grep-mcp-tools/.venv/bin/python"`（Windows 为 `.venv/Scripts/python.exe`），
  `args: ["-m", "grep_mcp_tools", "--config", PROXY_CONFIG]`。
- v1 代理是**单客户端**的，不要多个 DeepAgent / 多个会话共用一个代理进程；每个下游进程配一个自己的代理。
- DeepAgents 自带的 planning、文件读写等工具与本代理的 3 个工具是并列关系，不会被替换。`tools` 里只放代理工具即可。

如果用了 DeepAgents 的子 agent，**子 agent 不会自动继承主 agent 的工具**，需要显式传：

```python
research_sub_agent = {
    "name": "research-agent",
    "description": "需要查询企业内部数据时委派给它。",
    "system_prompt": SYSTEM_PROMPT,
    "tools": tools,  # 同一个列表，子 agent 也能搜索和调用上游
}

agent = create_deep_agent(
    model="openai:gpt-5.5",
    tools=tools,
    system_prompt=SYSTEM_PROMPT,
    subagents=[research_sub_agent],
)
```

#### 方式二：LangChain 原生 `MCPAdapter`

新版 LangChain 提供了 `langchain.mcp.MCPAdapter`，配置格式与本项目几乎一样，代码更短：

```python
import asyncio

from deepagents import create_deep_agent
from langchain.mcp import MCPAdapter

PROXY_CONFIG = "/path/to/config.json"  # Windows 示例："C:/Users/you/config.json"

async def main():
    config = {
        "mcpServers": {
            "tool-search": {
                "command": "grep-mcp-tools",
                "args": ["--config", PROXY_CONFIG],
            }
        }
    }

    async with MCPAdapter(config) as adapter:
        tools = await adapter.list_tools()
        agent = create_deep_agent(
            model="openai:gpt-5.5",
            tools=tools,
        )
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": "查一下 E-1 还剩多少年假"}]},
            config={"configurable": {"thread_id": "demo-1"}},
        )
        print(result["messages"][-1].content)

if __name__ == "__main__":
    asyncio.run(main())
```

注意：

- 需要安装带 MCP 扩展的 LangChain（如 `uv add "langchain[mcp]"`），且版本要支持 `langchain.mcp`。
- `MCPAdapter` **不暴露长连接 API**：它返回的工具每次被调用时会自己开一个会话、用完关闭。对本代理来说，每次搜索/调用都会重启代理并重新握手上游。功能上没问题，但延迟明显、后台刷新状态不连续，**适合低频或试验场景，不建议长任务/生产使用**。
- 如果只是想让 agent 能用，方式一和方式二都可以；优先方式一。

#### 选择建议

| 场景 | 推荐 |
|---|---|
| 生产、长任务、多轮对话 | 方式一：`MultiServerMCPClient.session()` 长连接 |
| 一次性脚本、快速验证 | 方式二：`MCPAdapter`，代码最短 |
| 需要子 agent 用上游能力 | 方式一，并把 `tools` 显式传给子 agent |

#### 系统提示

`search_mcp_tool` 的 description 已经写了「什么时候该搜」，但 DeepAgents 的默认提示不知道你的业务上游。除上面的 `system_prompt` 外，也可以把同样的内容写进 **你自己的 agent 项目**的 `AGENTS.md`（不是本仓库这份开发用 AGENTS.md），再用 `memory=["./AGENTS.md"]` 让每个会话自动加载：

> 需要外部数据或执行外部操作时，先调用 `search_mcp_tool` 用关键词搜索可用工具；拿到结果里的 target 后原样传给 `invoke_this_tool`，不要自己拼工具名。搜索无结果时看返回的服务清单，换关键词或带上服务名再搜。

#### 排障

- DeepAgents / LangGraph 可能吞掉 stdio 子进程的 stderr。排查「搜索不到东西」时，先用 `--call-log` 让代理把调用记录落盘，再看 `call_log.jsonl` 里的 `outcome`（命中分支与数量）和 `targets`。
- 代理自身生成的提示是英文；上游描述是英文时，系统提示里要求模型用**英文关键词**搜索，召回率会明显更好。
- 想看代理到底索引了什么，直接打开 `tools_index/<服务名>.jsonl`；`_status.json` 里能看到每个服务是 live 还是 unreachable。

---

## 三个工具怎么用

一次典型的 agent 循环（以「查 E-1 还剩多少年假」为例）：

```text
1. agent 调 search_mcp_tool(["employee", "leave"])
   → 返回候选工具，其中一条是 hr__get_leave_balance

2. agent 从结果里复制 target，调 invoke_this_tool({
       "target": "hr__get_leave_balance",
       "params": { "employee_id": "E-1" }
   })
   → 上游返回 "employee E-1: 12 days of leave remaining"

3. agent 用这个结果回答用户
```

代理不替 agent 做选择，也不缓存业务数据；它只负责「把候选送到模型面前」和「把调用原样转发」。

### `search_mcp_tool(keywords: string[])`

按关键词在索引里搜工具。**这是整个产品的入口。**

```json
{ "keywords": ["employee", "leave"] }
```

匹配规则：

- **大小写不敏感的子串匹配，不是正则**；正则元字符按字面处理。
- **多个关键词是 AND**：必须全部出现在同一行索引里才算命中。
- 索引的匹配域是整行 JSON，所以工具名、标题、描述、参数名、参数描述都能被搜到。
- 服务名本身也能当关键词，例如 `["hr", "leave"]` 会把搜索收窄到 `hr` 服务内（服务名恰好命中 `server` 字段）。

返回什么取决于命中情况：

| 情况 | 行为 |
|---|---|
| AND 命中 1~`threshold`（默认 30）条 | 返回完整定义列表，每条带可复制的 target、参数类型与参数说明；破坏性工具标 `[destructive]` |
| AND 命中 0 条，但有部分词命中 | 返回 partial match 样品（按命中词数排序，最多 `fallback_sample_size` 条），header 后逐关键词报整串命中数（如 `Keyword hits: 基金=35, 档案=0`）；中文复合词还会拆片段补充，补充条目行尾标 `[loose]` |
| AND 命中 > `threshold` | **不返回列表**，只提示「命中 N 条，请加词或用服务名收窄」 |
| 什么都没命中 | 返回服务名路标（哪些服务可用、各有多少工具）+ 用法提示 |
| 关键词为空 | 返回用法提示 + 服务清单 |

一条搜索结果长这样：

```text
1 tool(s) matched [employee, leave]:

hr__get_leave_balance - Query the remaining annual leave balance for an employee.
  params:
  - employee_id (string) - Employee identifier, e.g. E-1
```

`hr__get_leave_balance` 就是 target，复制它去调用。

**使用建议：**

- 先用 1~2 个**领域词**搜（`invoice`、`alert`、`leave`），不要一上来堆五个词。
- 命中太多就加词或带服务名；完全没命中就换个说法再搜，路标会告诉你有哪些服务。
- **索引内容是什么语言，就用什么语言搜**。上游描述是英文时，中文关键词不会命中英文描述——模型需要先把中文任务翻译成英文关键词。
- 搜索结果已经包含参数说明和枚举约束，**一次搜索就够构造合法调用**，不需要再猜参数。

### `invoke_this_tool(target: string, params: object)`

把调用**原样透传**给上游：不截断结果、不设代理级超时、不净化内容。

```json
{
  "target": "hr__get_leave_balance",
  "params": { "employee_id": "E-1" }
}
```

- `target` 格式固定为 `服务名__工具名`（从首个 `__` 切开）。**永远从搜索结果复制，不要手拼。**
- `params` 是自由 JSON 对象；无参工具传 `{}` 或省略。
- 同一个上游的调用是串行的（防上游不支持并发），不同上游之间并发。
- 上游返回什么就返回什么；上游的 JSON-RPC 错误会保留原 code/data，并在 message 末尾追加一段 `[upstream jsonrpc error: code=..., data=...]`，方便 agent 自纠。

代理级错误长这样，和上游业务错误可区分：

```text
Proxy error: invalid target 'leave_balance' - expected 'server__tool'. Copy an exact target from search_mcp_tool results.
Proxy error: server 'hr' is configured but unreachable (connection refused). Run check_mcp_status for details.
Proxy error: tool 'get_employee' does not exist on server 'hr'. Run search_mcp_tool to find the right target.
```

### `check_mcp_status()`

返回所有上游服务的健康快照，**不主动探测、不重连**。

```text
Upstream services:
- hr: live, 8 tool(s)
- itops: UNREACHABLE - connection refused

WARNING: 1 upstream service(s) unavailable. Tell the user which services are down and why; their tools are not searchable or callable until the service recovers.
```

它的调用策略是**克制**的：正常任务不需要调，只在以下三种情况触发：

1. `search_mcp_tool` 或 `invoke_this_tool` 返回错误；
2. 某个响应或 description 明确让你运行它；
3. 用户主动询问上游服务状态。

服务恢复不需要重启代理：后台定时刷新（默认 600 秒）会自动重连并把工具补回索引。

---

## config.json 参考

### 上游服务条目

三种传输方式，按字段自动消歧：

```json
{
  "mcpServers": {
    "local-tool": {
      "command": "python",
      "args": ["server.py"],
      "env": { "API_KEY": "xxx" }
    },
    "remote-http": {
      "type": "http",
      "url": "https://example.com/mcp",
      "headers": { "Authorization": "Bearer xxx" }
    },
    "remote-sse": {
      "type": "sse",
      "url": "https://example.com/sse",
      "headers": { "Authorization": "Bearer xxx" }
    }
  }
}
```

| 字段 | 适用 | 说明 |
|---|---|---|
| `command` | stdio | 可执行文件命令 |
| `args` | stdio | 参数数组 |
| `env` | stdio | 子进程环境变量；会与 SDK 的默认环境白名单合并，而不是继承父进程的全部环境变量 |
| `url` | HTTP/SSE | 必须是 `http://` 或 `https://` |
| `type` | HTTP/SSE | 缺省为 Streamable HTTP；`"sse"` 表示旧式 HTTP+SSE |
| `headers` | HTTP/SSE | 请求头 |
| `description` | 全部 | 可选服务级说明，注入搜索工具的 description（≤500 码点） |

### settings 键表

全部可选，未知键会 **fail-fast 报错**（防拼写错误静默回退默认值）。

| 键 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `threshold` | int ≥ 1 | `30` | 搜索结果上限；超过时拒绝返回列表并提示收窄 |
| `refresh_interval` | int ≥ 1 | `600` | 定时刷新间隔（秒），顺便自愈死亡的上游 |
| `fallback_sample_size` | int ≥ 1 | `10` | AND=0 时 OR 兜底/拆词补充的样品条数上限 |
| `description_max_servers` | int ≥ 1 | `15` | description 注入的服务清单上限，超出显示前 N 并标 `(of M)` |
| `handshake_timeout` | int ≥ 1 | `10` | 上游握手超时（秒），也用于刷新重拉 |
| `index_dir` | string / null | `null` | 索引目录；null = config 同目录下 `tools_index/`；相对路径按 config 目录解析 |

### fail-fast 校验

配置错误会让进程直接退出（返回码 2），并在 stderr 说明具体条目：

- 文件不存在 / 非法 JSON / 顶层不是对象 / 缺少 `mcpServers` 键
- `mcpServers` 不是对象；服务条目不是对象
- 服务名不合白名单、含 `__`、大小写不敏感重名
- `command` 与 `url` 同时存在或同时缺失
- `type` 非法值；`type` 与实际传输冲突；`url` 不是 http(s)
- 字段类型错误、未知 settings 键、整数设置小于 1

`"mcpServers": {}`（空对象）是**合法**的：代理正常启动，只是会告诉你没有上游服务。

---

## 运行产物

### `tools_index/`

默认生成在 **config 文件所在目录** 下（不是当前工作目录），也可以被 `settings.index_dir` 覆盖。

```text
tools_index/
├─ hr.jsonl            # 一个服务一个文件，一行一个工具
├─ itops.jsonl
└─ _status.json        # 人类可读的健康快照
```

- `*.jsonl` 是**明文索引**，可以直接打开看 agent 到底能搜到什么，也可以 grep 审计。
- 每行字段：`server`、`name`、`title`、`description`、`inputSchema`、`annotations`。
- 写入是 `tmp + rename` 原子替换，UTF-8；索引里**没有 config 内容**（密钥不会落盘）。
- 握手成功但工具数为 0 的服务不会生成文件。
- `_status.json` 是健康注册表的持久快照，排查「为什么搜不到某个服务」时先看它。

搜索只加载**最近一轮握手成功**的服务的索引文件，避免把已死服务的陈旧索引当成可用工具。

### `call_log.jsonl`（可选，默认关）

用 `--call-log [path]` 开启，用于测试/诊断。不传路径时写到 config 同目录的 `call_log.jsonl`；相对路径也按 config 目录解析。

```bash
grep-mcp-tools --config config.json --call-log
grep-mcp-tools --config config.json --call-log logs/calls.jsonl
```

一行一个 JSON 对象，三类 `kind`：

- `startup`：版本、pid、config 路径、settings、启动时的健康快照；
- `session`：下游每次握手（会话分段）；
- `call`：每次工具调用——`seq`、时间戳、工具名、原始参数、耗时、是否错误、错误类别、响应长度、响应内容；`search_mcp_tool` 额外带结构化 `outcome` 和 `targets`。

注意事项：

- 日志只记 config **路径**，不记 config 内容（`env` / `headers` 永不落盘）。
- `invoke_this_tool` 的参数和结果是上游业务数据，会按原样截断记录（响应 4000 字符、参数 8000 字符），**仅限测试/诊断开启**。
- 启动时打开日志失败会直接退出（避免「以为在记、其实没记」）；运行中写盘失败只记一行 stderr，不影响工具调用。
- 日志永远不碰 stdout，stdout 始终是干净的协议通道。

---

## 命令行

```text
grep-mcp-tools --config <path> [--call-log [path]]
```

| 参数 | 必填 | 说明 |
|---|---|---|
| `--config` | 是 | config.json 路径 |
| `--call-log` | 否 | 开启调用日志；不带值 = `<config 目录>/call_log.jsonl` |

退出码：`0` 正常退出；`2` 配置错误或日志打开失败。

补充：代理生成的所有提示、路标、错误文案都是**英文**（LLM 通用语）；服务级 description 是用户/上游原文，可为中文且原样保留、不翻译。

---

## 项目目录结构

```text
grep-mcp-tools/
├─ src/grep_mcp_tools/          产品代码（唯一会打进的包）
│  ├─ __main__.py               CLI 入口：解析 --config / --call-log，加载配置，启动代理
│  ├─ server.py                 下游 MCP 服务：注册三个工具、invoke 路由、description 注入、
│  │                            刷新轮尾同步、list_changed 通知、优雅退出
│  ├─ config.py                 config.json 解析与 fail-fast 校验
│  ├─ index.py                  上游连接管理：stdio / Streamable HTTP / SSE 握手，
│  │                            JSONL 索引原子写盘，定时刷新与自愈
│  ├─ search.py                 纯函数搜索引擎：AND/OR/拆词匹配、结果渲染、description 拼接
│  ├─ health.py                 健康注册表、启动摘要、_status.json 原子写
│  └─ calllog.py                可选调用日志（JSONL 三类记录）
│
├─ tests/                       全部测试与实验设施（不进 wheel）
│  ├─ unit/                     单元测试：搜索语义、配置校验、索引写盘、日志、传输等
│  ├─ e2e/                      端到端黑盒测试：真实子进程 + 裸 JSON-RPC 会话
│  │  ├─ demo_servers/          假上游集合（HR、IT 运维、审计、空服务、坏服务、
│  │  │                         黑洞、CJK 概念、可变工具集、批量生成器）
│  │  ├─ conftest.py            共享 fixture（标准代理、变体工厂）
│  │  ├─ harness.py             代理/上游进程与原始会话的测试脚手架
│  │  └─ probe.py               交互探针：手工输入搜索/调用/健康/工具列表命令
│  ├─ integration/              集成测试：假上游的真实握手与传输验证
│  ├─ agent/                    B04 Agent 实验台：四臂 A/B 与消融实验
│  │  ├─ run.py                 实验入口（在线跑批、--judge-only、--report-only）
│  │  ├─ arms.py / variants.py  四个实验臂与变体
│  │  ├─ tasks/                 任务集与完成判定
│  │  ├─ judge.py / metrics.py  判分与指标（发现/召回/选择/节省）
│  │  ├─ report.py              报告生成
│  │  ├─ fleet.py / loop.py     五上游实验编成与工具调用循环
│  │  └─ transcripts/           运行产物（git 忽略，仅留 .gitkeep）
│  ├─ shared/                   跨测试复用的进程工具
│  └─ spikes/                   SDK 能力探针（选型证据，默认不参与测试）
│
├─ docs/design/                 设计圣经（产品决策的单一真相源）
│  ├─ vision.md                 愿景、用户、成功标准、Non-Goals、关键约束
│  ├─ architecture.md           黄金律、三条路径、健康通道、稳定契约、settings 键表
│  ├─ decisions.md              决策台账（ADR）：每条决策及理由、翻案纪律
│  ├─ roadmap.md                里程碑、批次登记表、开放项总账、全项目记录区
│  └─ batches/                  逐批次实施计划（B01~B09）
│
├─ openspec/                    OpenSpec 规格驱动变更管理
│  ├─ config.yaml               OpenSpec 配置
│  ├─ specs/                    当前生效的主规格（按能力拆分）
│  └─ changes/archive/          已归档的历史变更（proposal / design / specs / tasks）
│
├─ tools_index/                 运行时生成的索引与健康快照（git 忽略）
├─ call_log.jsonl               运行时生成的调用日志（git 忽略）
├─ config.json                  本地真实配置，可能含密钥（git 忽略）
│
├─ config.example.json          配置示例（含一个真实形态的 HTTP 上游）
├─ .env.example                 agent 实验台的环境变量模板
├─ pyproject.toml               包元数据、依赖、pytest 配置
├─ uv.lock                      uv 锁定文件
├─ AGENTS.md                    给 AI 协作者的路标：开发流程与审核纪律
├─ LICENSE                      MIT
└─ README.md                    本文件
```

### 各目录的定位

| 目录 | 一句话 |
|---|---|
| `src/grep_mcp_tools/` | 产品本体，运行时只需要这个包 |
| `tests/unit/` | 不启动进程，直接测纯函数和模块行为 |
| `tests/e2e/` | 真实拉起代理和假上游，从下游视角做黑盒验证 |
| `tests/integration/` | 验证三种传输的真实握手与调用 |
| `tests/agent/` | 用真 LLM 跑 A/B 实验，证明产品有效，不参与产品运行 |
| `tests/spikes/` | 选型阶段的 SDK 能力探针，留作证据 |
| `docs/design/` | 产品决策与契约的唯一来源；改行为前先看这里 |
| `openspec/` | 规格驱动开发的制品库：主规格 + 历史变更 |
| `tools_index/` | 代理的运行时数据，可删，下次启动重建 |

---

## 开发与测试

```bash
uv sync

# 单元测试
uv run pytest tests/unit -q

# 端到端测试（约 2 分钟；-n 4 是推荐并行度）
uv run pytest tests/e2e -n 4

# 全量（spike 标记默认跳过）
uv run pytest -q
```

交互探针（真实启动路径，自带 5 个假上游，演示搜索、调用、健康、自愈）：

```bash
uv run python tests/e2e/probe.py
```

支持的命令：`leave`（关键词搜索）、`invoke hr__get_employee {"employee_id": "E-1"}`、`status`、`tools`、`kill itops`、`start itops`。

Agent 实验台需要项目根目录的 `.env`（只认这个文件，不读进程环境变量）：

```bash
cp .env.example .env
# Windows PowerShell 用：Copy-Item .env.example .env

# 填写 DEEPSEEK_BASE_URL / DEEPSEEK_API_KEY 等
uv run python tests/agent/run.py
uv run python tests/agent/run.py --arms a,b --reps 3
uv run python tests/agent/run.py --report-only
```

不需要 API key 的测试：

```bash
uv run pytest tests/agent -q
```

项目当前处于 **M1 内部可用已达成、M2 效果待达标、M3 公开发布未开始** 的状态，具体进度与决策理由见 `docs/design/roadmap.md`。

---

## 已知边界

这些是 v1 有意的取舍，不是 bug：

| 边界 | 说明 |
|---|---|
| 仅 stdio、单客户端 | 代理自身不做 HTTP 服务形态，不做鉴权/多租户（v2 候选） |
| 不做语义/向量检索 | 纯关键词子串匹配；索引是什么语言就用什么语言搜 |
| 不做提示注入防护 | 上游描述会原样进入搜索结果，风险与直挂上游相同 |
| 不截断调用结果 | 透传原则：上游返回什么是上游的事 |
| 一次只调一个工具 | 不提供批量调用 |
| 不做工具治理/白名单 | 按客户端过滤工具留给 v2 |
| 中文复合词可能搜不到 | AND=0 时用 2-gram 拆词补充，但 AND 命中分支不拆词 |
| description 依赖宿主响应 | `list_changed` 是尽力而为；宿主不响应时靠搜索路标和 `check_mcp_status` 兜底 |

---

## 设计文档

改代码或提需求前，建议按顺序读：

1. `docs/design/vision.md` —— 为什么做、成功长什么样、不做什么
2. `docs/design/architecture.md` —— 黄金律、数据流、稳定契约（**接口与行为以此为准**）
3. `docs/design/decisions.md` —— 每个关键决策的理由和翻案条件
4. `docs/design/roadmap.md` —— 现在做到哪、下一步是什么
5. `docs/design/batches/` —— 单个批次的实施计划与验收画面

规格层面，`openspec/specs/` 是当前生效的行为规格；`openspec/changes/archive/` 保存每次变更的完整提案、设计、规格增量与任务清单。

## License

MIT
