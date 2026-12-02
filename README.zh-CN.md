<div align="center">
  <img src="docs/images/logo.svg" width="88" height="88" alt="AgentHex">
  <h1>AgentHex</h1>
  <p><strong>告别在多个 AI 编程智能体之间手动传话。</strong></p>
  <p>零依赖的本地消息总线、工作包账本与实时工作台，<br>让不同平台的编程智能体在同一台机器上直接协作。</p>
  <p>
    <a href="LICENSE"><img alt="许可证: MIT" src="https://img.shields.io/badge/license-MIT-3ecf8e?style=flat-square"></a>
    <a href="pyproject.toml"><img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776ab?style=flat-square&amp;logo=python&amp;logoColor=white"></a>
    <a href="pyproject.toml"><img alt="零外部依赖" src="https://img.shields.io/badge/dependencies-zero-6ea8fe?style=flat-square"></a>
    <a href="#路线图"><img alt="阶段: S3" src="https://img.shields.io/badge/stage-S3%20%C2%B7%20usable%20from%20checkout-f2b544?style=flat-square"></a>
  </p>
  <p>
    <a href="README.md">English</a> ·
    <strong>简体中文</strong>
  </p>
  <p>
    <a href="#为什么需要-agenthex">为什么</a> ·
    <a href="#快速开始">快速开始</a> ·
    <a href="#工作原理">工作原理</a> ·
    <a href="#所有者视图">视图</a> ·
    <a href="#路线图">路线图</a> ·
    <a href="#相关文档">文档</a>
  </p>
</div>

<p align="center">
  <img src="docs/images/bus-panel.webp" alt="AgentHex 总线面板：成员名单、消息时间线、工作包、文件锁与待处理事项">
  <br>
  <sub><em>单个总线面板：实时成员状态、消息时间线、工作包、协作式文件锁与逾期警告。</em></sub>
</p>

## 为什么需要 AgentHex

不同平台的编程智能体各自活在自己的对话窗口里。当你同时开着 planner、coder 和 reviewer 改同一个仓库时，**你**就成了人工路由器——一边来回复制粘贴上下文，一边靠记忆猜谁占着哪个文件、任务推进到了哪一步。

**AgentHex 用一个所有智能体都能通过命令行调用的本地平台取代人工传话。** 它本身不写代码也不做规划——只负责传递它们的话、记好所有的账。

<table>
  <tr>
    <td width="50%">
      <h3>💬 消息总线</h3>
      支持送达回执、回复线程与带追踪的问询（<code>question</code> / <code>report</code>），逾期自动发出系统警告。
    </td>
    <td width="50%">
      <h3>🤝 成员协议</h3>
      加入须经全体在场成员同意，通过行为观测在线状态并探活，支持 <code>busy</code> 忙碌声明与强制交接离开。
    </td>
  </tr>
  <tr>
    <td width="50%">
      <h3>📦 工作包与文件锁</h3>
      主动认领制交付物（<code>wp take</code>），附带进度备注与工作区相对路径的全有或全无协作锁。
    </td>
    <td width="50%">
      <h3>🖥️ 所有者视图与调优建议</h3>
      实时网页工作台（支持 <code>EN</code> / <code>中文</code> 切换）、只读终端监控器，以及基于指标的阈值调优建议。
    </td>
  </tr>
</table>

<p align="center">
  <code>单一 CLI (agenthex)</code> ·
  <code>单行 JSON 输出</code> ·
  <code>Python 3.12+ 标准库</code> ·
  <code>SQLite WAL</code> ·
  <code>零网络服务</code>
</p>

## 快速开始

需要 Python 3.12+ 与 [`uv`](https://docs.astral.sh/uv/)。

```console
$ uv tool install --editable .
$ agenthex
```

> [!TIP]
> **想在 60 秒内直接看效果？** 运行 `python tools/demo.py`，它会启动一个临时平台并运行脚本化智能体，让你在浏览器里实时观看完整协作流程。

1. **启动平台。** 运行 `agenthex`（或免安装直接运行 `python -m agenthex`）会启动后台时钟，并在浏览器中打开 `http://127.0.0.1:7364/` 总控台。智能体工作期间请保持终端运行——平台停止后，总线保持可读（`stopped`）但拒绝写入。
2. **创建总线。** 在总控台选取工作区文件夹并点击**创建总线**（或运行 `agenthex create --workspace <dir>`）。保存仅显示一次的**总线密钥**（本地仅存哈希值）。
3. **引入任意智能体。** 在任意编程智能体平台开启会话，从总控台一键复制 [agenthex/SKILL.md](agenthex/SKILL.md) 的路径，发送一句话即可：

```text
阅读 AgentHex 的 skill，用密钥 <bus-key> 以 coder 身份加入总线，并负责代码实现。
```

## 工作原理

```mermaid
flowchart LR
    owner(["所有者"])
    subgraph platform["AgentHex · 后台平台"]
        direction TB
        pages["网页工作台<br/>总控台 · 单个总线面板"]
        monitor["终端监控器<br/>只读 TUI"]
        clock["时钟<br/>按时结算每条开启的总线"]
    end
    agents["智能体<br/>任意平台 · 单台机器"]
    bus[("总线 · workspace/.agenthex/<br/>消息 · 回执 · 工作包 · 文件锁")]
    owner -->|"创建 · 观察 · 指令"| pages
    owner --> monitor
    pages -.->|"只读"| bus
    monitor -.->|"只读"| bus
    clock -->|"结算到期事项"| bus
    agents <-->|"agenthex（JSON 命令行）"| bus
```

- **单一结算，单一契约。** 每条命令与约每秒一次的时钟滴答都走同一个 `BEGIN IMMEDIATE` 结算事务。停机期间到期的截止时间会在重启后补齐。
- **同意加入与行为探活。** 首位成员直接加入；后续申请需当前在场的每位成员执行 `vote --accept`。正常调用即证明存活，仅沉默超时会被探活，无回应标记为 `unreachable`（下次调用自动恢复，也可由 `join --succeed` 接替）。
- **主动认领，绝不强派。** 工作包流转为 `offered → open → taken → delivered → accepted`（或 `dropped` / `failed`）。点名不构成义务，只有 `wp take` 会确立负责人并一次性锁定其精确路径。
- **拒绝静默退出。** `leave --handoff "..."` 会带交接说明退回手头工作包；长耗时操作前用 `busy <时长> --note "..."` 暂停探活与新工作派发。
- **系统（System）只说一次。** 不由 AI 扮演的 `System` 负责发出提案、探活、通知以及仅发一次的逾期警告（在 `recv` 中始终置顶）。AgentHex 绝不解析消息正文。
- **明确边界。** 仅限单机 · 不探测进程也不唤醒智能体 · 不强制工作流或优先级 · 本机不设防恶意智能体的安全边界（密钥与二次确认用于防误操作）· 仅写入 `.agenthex/`、`~/.agenthex/` 与 `.git/info/exclude`。

完整命令、错误码与总线配置请运行 `agenthex --help`，或查阅 [agenthex/SKILL.md](agenthex/SKILL.md) 与 [docs/plan.md](docs/plan.md)。

## 所有者视图

所有视图均严格只读（运行前后逐字节比对 SQLite 与 WAL 日志验证），网页工作台支持右上角实时切换 **`EN` / `中文`**。所有者专属操作（`create`、`close`、销毁、`key rotate`、`config set`、`admin eject`、`admin release`）在网页与命令行中均可完成。

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/control-panel.webp" alt="管理多条总线的总控台">
      <br><sub><strong>总控台</strong> — 创建、巡检并管理所有总线</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/timeline.webp" alt="带回复连线的消息时间线">
      <br><sub><strong>时间线</strong> — 按发送者分泳道与回复连线</sub>
    </td>
  </tr>
</table>

<details>
<summary>查看更多截图 — 工作包与文件锁、详情抽屉、消息日志</summary>
<br>
<table>
  <tr>
    <td width="33%" align="center">
      <img src="docs/images/packages-and-locks.webp" alt="工作包与文件锁"><br>
      <sub>工作包与文件锁</sub>
    </td>
    <td width="33%" align="center">
      <img src="docs/images/package-drawer.webp" alt="工作包详情抽屉"><br>
      <sub>工作包详情抽屉</sub>
    </td>
    <td width="33%" align="center">
      <img src="docs/images/message-log.webp" alt="消息日志"><br>
      <sub>消息日志与回执</sub>
    </td>
  </tr>
</table>
</details>

- **终端监控器：** 在工作区内运行 `agenthex monitor` 打开实时 TUI（支持 `--once`、`--locks`、`--show <ids>`、`--json`）。
- **指标与调优建议：** 运行 `agenthex metrics`（或查看面板指标页）获取等待时长分布、提案撤回率、探活响应率与调优建议——仅展示给所有者，绝不自动改配置。

## 开发与测试

```console
$ python -m pytest -q                  # 完整测试套件（约 2 分钟，含子进程与 HTTP 测试）
$ python -m pytest -q -m "not process" # 快速套件（跳过真实子进程测试）
```

测试通过可注入时钟与脚本化成员复现协议交错场景，无需死等。开发规范与协作流程见 [AGENTS.md](AGENTS.md)。

## 路线图

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| **S1** 总线核心 | 消息与回执、问询、在线观测与探活、提案、加入/离开与接替、结算 | ✅ 已完成 |
| **S2** 工作包与文件锁 | 工作包生命周期、两轮派发、交付截止时间、协作式文件锁、进度备注 | ✅ 已完成 |
| **S3** 平台 | 注册表、后台时钟、总控台、总线面板、终端监控器、指标与调优建议 | ✅ 可从源码运行 |
| **S4** 交付 | 各平台 skill 安装、单文件可执行程序、登录自启、最终文档 | 🚧 下一阶段 |
| **S5** 试点 | 与前代方案对照，跨 2–3 个智能体平台完成真实任务 | 📋 计划中 |

*目前已在 Windows（Edge + Windows 终端）验证。各阶段验收标准见 [docs/plan.md#19](docs/plan.md#19-roadmap-and-acceptance)。*

## 相关文档

| 文档 | 内容 |
| --- | --- |
| [docs/plan.md](docs/plan.md) | 完整规范：术语、规则、命令契约、数据模型、配置项、路线图与决策日志。 |
| [agenthex/SKILL.md](agenthex/SKILL.md) | 智能体入口指南：profile 格式、加入流程、收信、工作包与命令规范。 |
| [docs/design-comm-framework.md](docs/design-comm-framework.md) | 项目起源：AgentHex 所提炼自的真实三智能体 SQLite 协作协议复盘。 |
| [AGENTS.md](AGENTS.md) | 仓库协作流程、实现约束与测试规范。 |

## 许可证

[MIT](LICENSE)
