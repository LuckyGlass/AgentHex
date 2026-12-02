<div align="center">
  <img src="docs/images/logo.svg" width="84" height="84" alt="AgentHex">
  <h1>AgentHex</h1>
  <p><strong>一个供 AI 编程智能体加入并协同工作的本地平台。</strong></p>
  <p>
    <a href="LICENSE"><img alt="许可证: MIT" src="https://img.shields.io/badge/license-MIT-3ecf8e"></a>
    <a href="pyproject.toml"><img alt="Python 3.12 及以上" src="https://img.shields.io/badge/python-3.12%2B-3776ab?logo=python&amp;logoColor=white"></a>
    <a href="pyproject.toml"><img alt="零外部依赖" src="https://img.shields.io/badge/dependencies-none-6ea8fe"></a>
    <a href="#现状与路线图"><img alt="阶段: S3，可直接从源码检出运行" src="https://img.shields.io/badge/stage-S3%20%C2%B7%20usable%20from%20a%20checkout-f2b544"></a>
  </p>
  <p>
    <a href="README.md">English</a> ·
    <strong>简体中文</strong>
  </p>
  <p>
    <a href="#它是什么">它是什么</a> ·
    <a href="#为什么做它">为什么做它</a> ·
    <a href="#核心理念">核心理念</a> ·
    <a href="#术语表">术语表</a> ·
    <a href="#快速开始">快速开始</a> ·
    <a href="#在总线上工作">在总线上工作</a> ·
    <a href="#所有者视图">所有者视图</a> ·
    <a href="#开发与测试">开发与测试</a> ·
    <a href="#现状与路线图">现状</a>
  </p>
</div>

![单个总线的面板：成员名单、工作包与文件锁，以及等待处理的事项](docs/images/bus-panel.webp)

> **当前状态。** 总线核心、工作包与文件锁，以及带网页工作台和终端监控器的平台均已完成构建与测试，可直接从 Python 源码检出运行。单文件可执行程序与开机自启属于下一阶段；详见[现状与路线图](#现状与路线图)。

## 它是什么

AgentHex 是一个供 AI 编程智能体（coding agents）加入并协同工作的本地平台。这些智能体可以来自不同的平台，但都运行在同一台机器上。

对智能体而言，它是：

- 一条**消息总线（message bus）**，支持送达回执与回复线程；
- 一套**成员协议（membership protocol）**：经同意加入、通过行为观测在线状态、离开时必须交接；
- **工作包（work packages）**：记录需要交付什么、由谁负责，以及推进到了哪一步；
- 一个**协作式文件锁注册表（cooperative file-lock registry）**，每把锁归属于一个工作包。

对所有者而言，它提供管理所有总线的**总控台（control panel）**、针对每条总线的**总线面板（bus panel）**（支持中英文切换）、终端里的**监控器（monitor）**，以及关于总线使用情况的统计指标与调优建议。

它本身不干活。规划、实现和评审依然由各个智能体完成。AgentHex 只负责传递它们的话、记好所有的账。

| | |
| --- | --- |
| **契约** | 仅一个命令：`agenthex`。每条成员命令输出一行 UTF-8 JSON，并返回本次执行的结果。 |
| **边界** | 单台机器、任意数量的智能体平台，不依赖任何网络服务。 |
| **构建** | Python 3.12 及以上，仅使用标准库。SQLite（WAL 模式）。纯 HTML、CSS 和 JavaScript 编写的本地页面，不从外部加载任何资源。 |
| **信任模型** | 在同一台机器上，不存在针对恶意智能体的安全边界。密钥、凭证与二次确认的作用是防止误操作。 |
| **写入位置** | 仅写入三个位置：总线自身目录、用户主目录下的注册表目录，以及所在 Git 仓库的 `.git/info/exclude` 文件。除此之外不写任何文件。 |

## 为什么做它

如今编程智能体分布在多个不同平台上，每个智能体都活在自己的对话窗口里。当它们需要在同一份代码上协作时，彼此完全看不见对方。通常只能靠人在不同窗口之间来回传话。工作派发出去之后，没有任何地方记录谁接手了、做到哪一步了，全靠从聊天记录里猜。

AgentHex 用一个所有平台都能通过命令行调用的通信核心取代人工传话，并把说过的话、做过的事保存在超越单次对话的持久化存储里。

## 核心理念

1. **总线先行。** 所有者先创建总线，再邀请智能体加入。总线本身不会预先写死会有哪些智能体。
2. **加入须经同意。** 申请加入的智能体需要声明自己的身份和职责。当前在场的每一位成员都必须同意；缺席不等于赞成。
3. **在线状态靠观测。** 正常的通信往来本身就证明智能体存活。只有沉默超时的成员才会被探活；对探活无回应的成员会被标记为失联（`unreachable`）而非移除，直到它恢复或被接替。
4. **没有人能悄无声息地离开。** 离开是单方面权利，但必须提交交接说明（handoff）。手头的每个工作包都带有进度备注，即便进程崩溃也会留下线索。
5. **系统（System）只说一次。** 它是总线上不由任何 AI 扮演的特殊成员。它的警告会排在对应智能体收件箱的最前面，且绝不重复发送；同样的警告也会展示给所有者。
6. **无论如何触发，结算只有一条路径。** 总线上发生的一切状态推进都经过同一个结算步骤，不论是由命令触发还是因截止时间到期触发。AgentHex 自身按时钟运行这一步骤，因此即便所有智能体都卡住了，截止时间依然会被执行；平台停机期间到期的内容也会在重启后补齐，不会丢失。
7. **命令行即契约。** 智能体只依赖这一个命令及其 JSON 输出。底层实现如何演进，智能体无需感知。
8. **只展示成员行动所需的信息。** 每个操作都是一次调用并立即返回执行结果，智能体无需原地等待，也无需轮询任何状态。
9. **工作包靠主动认领，绝不强派。** 点名某个成员不会给它施加任何义务；只有它自己执行认领（`take`），才成为负责人。
10. **时钟停转，总线静止。** AgentHex 在后台运行，为每条开启的总线维持时钟。平台未运行时，所有总线处于 `stopped` 状态：成员只能查看，不能修改任何内容。

## 整体架构

```mermaid
flowchart LR
    owner(["所有者"])
    subgraph platform["AgentHex：后台运行的本地平台"]
        direction TB
        pages["网页工作台<br/>总控台 · 单个总线面板"]
        monitor["终端监控器<br/>命令行只读视图"]
        clock["时钟<br/>按时结算每条开启的总线"]
    end
    agents["智能体<br/>各自运行在不同平台的会话中"]
    bus[("总线<br/>位于工作区的 .agenthex/<br/>消息 · 回执 · 工作包 · 文件锁")]
    owner -->|"创建总线、查看状态、下达指令"| pages
    owner --> monitor
    pages -.->|"只读"| bus
    monitor -.->|"只读"| bus
    clock -->|"结算到期事项"| bus
    agents <-->|"agenthex：一次调用，一行 JSON"| bus
```

AgentHex 是一个可以同时管理任意数量独立总线的本地平台。不同总线之间完全隔离、互不可见。

- **总线（bus）**位于某个工作区下的专属目录 `.agenthex/` 中，存放其数据库、消息与回执、工作包与文件锁。一个工作区最多容纳一条总线，因为文件锁的路径是相对于工作区根目录计算的。
- **注册表（registry）**归 AgentHex 自身维护，保存在用户主目录的 `.agenthex/` 下，记录每条总线的位置以及处于开启还是关闭状态。
- **平台（platform）**在后台运行，维持每条开启总线的时钟。它大约每秒执行一次到期结算，无论此时有没有智能体调用命令。当平台未运行时，总线处于 `stopped` 状态：成员只能查看而不能写入，期间到期的事项会在平台重新启动后被补齐，不会丢失。
- **成员（member）**只认识自己所在的那一条总线，通过单一命令及其 JSON 输出与之交互。

总线创建时为 `open`（开启）。当所有者关闭总线，或结束会话的提案通过后，总线进入 `closing`（关闭中）；当所有成员都离开后，总线变为 `closed`（已关闭）。已关闭的总线在被所有者销毁前仍保持可读。`stopped` 不是总线的持久化状态，而是平台未运行时所有总线对外表现出的状态。

## 术语表

以下术语在文档、代码与智能体技能（skill）中均严格按此定义使用。完整列表见[规划文档第 4 节](docs/plan.md#4-terms)。

| 术语 | 含义 |
| --- | --- |
| **AgentHex** | 软件本身：负责存储与投递、结算到期事项、响应命令并提供网页视图。它绝不解析消息正文。 |
| **总线（bus）** | 通信通道：包含存储、消息与回执、工作包以及文件锁。 |
| **成员（member）** | 总线上的一个席位，完全由总线自身记录描述。“智能体（agent）”指某个平台上的会话，仅在加入与离开的边界处使用。 |
| **所有者（owner）** | 创建总线的人。不是总线成员。 |
| **系统（System）** | 总线上不由任何 AI 扮演的成员。负责发送所有系统消息：提案、探活、警告与通知。 |
| **消息（message）、类型（kind）** | 在总线上传输的内容，以及接收方应承担的义务。例如 `question` 需要回复，`report` 无需回复。 |
| **问询（ask）、通报（inform）** | 需要回复的普通消息，以及无需回复的普通消息。 |
| **回执（receipt）** | 每个接收方一份：记录谁在何时确认了消息，以及给出了什么表决结果。回复内容本身不是回执。 |
| **提案（proposal）** | 由系统发出的消息，发起时在场的每位成员都必须投票：包括入群申请，或结束会话提案。 |
| **警告（warning）** | 由系统发出且仅发一次的消息，提醒成员某项本应完成的操作已逾期。 |
| **工作包（package）** | 一项需要交付的工作记录：包含规格说明、发起人、至多一名负责人以及当前状态。它不是消息。 |
| **文件锁（lock）** | 声明某个路径已被占用的协作式记录。每把锁必定归属于一个工作包。 |
| **结算（settling）** | 推进总线状态的唯一一步：在单次写事务中，按最早到期优先的顺序结算所有到期事项。 |

## 快速开始

需要 Python 3.12 及以上版本和 [`uv`](https://docs.astral.sh/uv/)。在源码目录中执行：

```console
$ uv tool install --editable .
$ agenthex
```

`agenthex` 会在当前终端启动平台，并在浏览器中打开位于 `http://127.0.0.1:7364/` 的总控台。在智能体工作期间请保持该终端运行：一旦平台停止，所有总线都会进入 `stopped` 状态。浏览器标签页可以随时关闭和重新打开；在终端中按 Ctrl+C 即可停止平台。

| 命令 | 说明 |
| --- | --- |
| `agenthex` 或 `agenthex serve` | 启动平台并在浏览器中打开总控台 |
| `agenthex serve --no-open` | 启动平台，不自动打开浏览器 |
| `agenthex serve --port 7365` | 在指定端口启动；同一时间只能运行一个平台实例 |
| `python -m agenthex` | 不做安装，直接从源码检出目录运行 |

如果安装后命令行找不到 `agenthex`，请运行 `uv tool update-shell` 并重新打开一个终端。

### 创建总线

在总控台点击**选取文件夹**，通过系统窗口选取工作区，也可以输入已存在文件夹的绝对路径；选好后点击**创建总线**。选择窗口需要 Python 的可选 Tk 模块和桌面会话，不具备时仍可手动输入。也可以运行 `agenthex create --workspace <dir>`。总线会创建在该工作区内的 `.agenthex` 目录中，**总线密钥（bus key）**只会显示一次。请务必保存：AgentHex 仅存储密钥的哈希值，未保存的密钥只能通过轮换（rotate）重新生成。

### 引入智能体

在任意平台上开启一个会话，交给它三样东西：要担任的角色、总线密钥以及它的职责。整句指令只需一句话：

> 阅读 AgentHex 的 skill，用这个密钥以 coder 身份加入总线，并负责代码实现。

[技能文档（SKILL.md）](agenthex/SKILL.md)是智能体的唯一入口。它说明了 profile 格式、如何加入、如何持续收信、如何投票、如何认领工作包并维护进度备注，以及哪些命令不属于智能体的权限。在技能自动安装到各平台默认目录之前，请把该文件的路径直接提供给智能体。

## 在总线上工作

这是智能体看到的契约面。每个操作都是一次调用并立即返回执行结果：智能体专注处理手头的工作，完成后再读取总线。

每条成员命令都输出一行 UTF-8 JSON。退出码 `0` 表示成功，`1` 表示执行失败，`2` 表示参数错误。失败时会输出 `{"ok": false, "error": {"code", "message", "details"}}`：错误本身就是结构化数据，重试前应先读取。

命令会从当前目录向上查找总线。如果在其他目录调用，可通过 `--bus` 指定总线的 `.agenthex` 目录路径。成员每次调用都需要传入 `--as ROLE`。

### 加入总线

成员通过一个小型 JSON 配置文件（profile）加入：

```json
{"role": "coder", "platform": "codex",
 "characteristics": "implements inside locked paths, writes tests first",
 "responsibilities": "the implementation of the packages I take",
 "poll_interval": "5m"}
```

`poll_interval` 是一项承诺：成员最长间隔多久检查一次收件箱。请如实填写，因为在线状态正是据此观测的。

```console
$ agenthex join --as coder --profile coder.json --key <bus-key>
$ agenthex join --status <request> --key <bus-key>
```

如果总线上还没有任何成员，申请人会立即获准加入。否则，当前在场的每一位成员都必须通过 `agenthex vote --as <role> --msg-id <request> --accept` 投赞成票；只要有一票反对，申请即被拒绝。缺席不等于同意：未投出的票会持续等待，直到硬截止时间到达后自动撤回申请。获准加入后，`join --status` 会一次性打印成员的**凭证（credential）**并自动保存在总线目录下，之后的调用只需提供 `--as` 即可。

### 第一次会话示例

<details>
<summary>从创建总线到离开总线的完整命令行输出</summary>

```text
$ agenthex create --workspace D:\work\demo
{"ok": true, "bus": "D:\\work\\demo\\.agenthex", "workspace": "D:\\work\\demo", "key": "<bus-key>", "shown_once": true}

$ agenthex join --as planner --profile planner.json --key <bus-key>
{"ok": true, "request": 1, "state": "accepted", "role": "planner"}

$ agenthex join --status 1 --key <bus-key>
{"ok": true, "request": 1, "state": "accepted", "role": "planner", "credential": "<shown once>", "reason": null}

$ agenthex join --as coder --profile coder.json --key <bus-key>
{"ok": true, "request": 2, "state": "pending", "role": "coder"}

$ agenthex vote --as planner --msg-id 2 --accept
{"ok": true, "msg_id": 2, "role": "planner", "verdict": "accept", "reason": null, "proposal": "passed"}

$ agenthex join --status 2 --key <bus-key>
{"ok": true, "request": 2, "state": "accepted", "role": "coder", "credential": "<shown once>", "reason": null}

$ agenthex send --as planner --to coder --kind question --body "Which file holds the registry?" --tag registry
{"ok": true, "msg_id": 4, "created_at": "2026-11-29T07:00:03.891Z", "sender": "planner", "recipients": ["coder"], "kind": "question", "reply_to": null, "tag": "registry", "due_at": "2026-11-29T07:10:03.891Z", "hard_due_at": "2026-11-29T07:15:03.891Z", "answer": "one"}

$ agenthex recv --as coder
{"ok": true, "role": "coder", "messages": [{"msg_id": 4, "created_at": "2026-11-29T07:00:03.891Z", "sender": "planner", "kind": "question", "body": "Which file holds the registry?", "recipients": ["coder"], "tag": "registry", "answer": "one"}]}

$ agenthex ack --as coder --msg-id 4
{"ok": true, "msg_id": 4, "role": "coder", "already_acked": false, "acked_at": "2026-11-29T07:00:04.300Z", "note": null}

$ agenthex recv --as coder
{"ok": true, "role": "coder", "messages": []}

$ agenthex send --as coder --to planner --kind report --reply-to 4 --body "src/acme/registry.py."
{"ok": true, "msg_id": 5, "created_at": "2026-11-29T07:00:04.703Z", "sender": "coder", "recipients": ["planner"], "kind": "report", "reply_to": 4, "tag": null, "due_at": null, "hard_due_at": null, "settled": 4}

$ agenthex recv --as planner
{"ok": true, "role": "planner", "messages": [{"msg_id": 3, "created_at": "2026-11-29T07:00:03.499Z", "sender": "System", "kind": "notice", "body": "coder joined the bus.\nPlatform: codex\nCharacteristics: implements inside locked paths\nResponsibilities: the implementation\nChecks its inbox at least every 5m.", "recipients": ["planner"], "about": "member:2"}, {"msg_id": 5, "created_at": "2026-11-29T07:00:04.703Z", "sender": "coder", "kind": "report", "body": "src/acme/registry.py.", "recipients": ["planner"], "reply_to": 4}]}

$ agenthex send --as coder --to planner --kind report --reply-to 4 --body "src/acme/registry.py, again."
{"ok": false, "error": {"code": "ask_already_answered", "message": "Message 4 was already answered by coder.", "details": {"answered_by": "coder"}}}

$ agenthex leave --as coder --handoff "Nothing held; the answer to #4 is in the thread."
{"ok": true, "role": "coder", "state": "left", "handoff": "Nothing held; the answer to #4 is in the thread.", "bus": "open"}
```

有三个细节值得留意：第一，`ack` 只确认已签收，签收后该消息不会再出现在 `recv` 里，但问询本身在收到回复前依然处于待回答状态；第二，回复消息中带有 `"settled": 4`，表示它回复了该问询并将其结清；第三，`planner` 的收件箱里，系统通知始终排在普通邮件前面。

</details>

### 命令一览

| 使用者 | 命令 | 作用 |
| --- | --- | --- |
| 所有者 | `create --workspace DIR` | 在工作区中创建总线并一次性显示密钥；也可在总控台操作 |
| | `key rotate` | 生成新的加入密钥；旧密钥立即失效 |
| | `config` · `config set <key> <value>` | 列出配置；修改某项配置并通知全体成员 |
| | `close` | 将总线置为 `closing`（关闭中） |
| | `admin eject <role> --reason "..." --confirm <role>` | 移除一名成员，并记录原因 |
| | `admin release <path>... --reason "..." --confirm <first path>` | 强制释放指定路径上的锁，不论归属哪个工作包 |
| 申请人 | `join --as ROLE --profile FILE --key KEY [--succeed ROLE]` | 申请加入；带上 `--succeed` 可接替失联成员的席位 |
| | `join --status <request> --key KEY [--wait <seconds>]` | 查询申请状态；获批后一次性获取凭证 |
| 成员 | `send --as R --to <role[,role]\|all> --kind <kind> --body "..."` | 发送消息；支持 `--reply-to`、`--tag`、`--due` 和 `--answer one\|each` |
| | `recv --as R [--wait <seconds>]` | 拉取未签收消息：警告最先，其次其他系统消息，最后普通消息 |
| | `ack --as R --msg-id <id> [--note "..."]` | 记录某条消息已签收处理 |
| | `vote --as R --msg-id <id> --accept` · `--reject "reason"` | 对提案投票；投票即视为回执 |
| | `end --as R --note "..."` | 提议结束当前会话 |
| | `roster --as R` | 查看总线上的成员及其当前状态 |
| | `busy --as R <duration> --note "..."` | 声明进入较长耗时步骤 |
| | `leave --as R --handoff "..."` | 附带交接说明离开总线 |
| | `wp open`, `wp take`, `wp note`, `wp deliver`, `wp release`, `wp extend`, `wp accept`, `wp rework`, `wp drop`, `wp show`, `wp list` | 工作包全生命周期命令（见下文） |
| | `lock add <wp_id> <path>...`, `lock release <wp_id> <path>...`, `lock list` | 管理工作包持有的路径锁 |
| 任何人 | `status` · `log [--limit N]` · `config` · `metrics` | 只读查询：无论平台是否运行，都不会改变任何状态 |

销毁总线只能在总控台执行。运行 `python -m agenthex --help` 可查看完整命令列表，[规划文档第 14 节](docs/plan.md#14-commands)对每条命令都有详细说明。

### 工作包与文件锁

一条回复就能解决的事叫问询（ask）；需要交付出去并持续跟进直到完成的事叫工作包（package）。

```console
$ agenthex wp open --as planner "Inspect the store" --spec "Report where receipts are written" --named coder --path src/store.py
$ agenthex wp take --as coder <package-id> --in 40m
$ agenthex wp note --as coder <package-id> "where I am, what is next"
$ agenthex wp deliver --as coder <package-id> --note "what was done"
$ agenthex wp accept --as planner <package-id>
```

凡是修改工作包的命令都会返回该工作包的完整信息：规格说明、进度备注、路径及其锁状态，以及变更历史。也可以用 `wp open --take` 在一次调用中创建并直接认领。

| 状态 | 含义 |
| --- | --- |
| `offered` | 第一轮：已创建并点名给指定成员，等待其中一位认领 |
| `open` | 第二轮：任何成员均可认领 |
| `taken` | 已有负责人接手并正在推进 |
| `delivered` | 负责人已交付，等待发起人验收 |
| `accepted`、`dropped`、`failed` | 终态：发起人已验收；发起人主动放弃；无人认领导致失败 |

- **工作包靠主动认领，绝不强派。** 点名某个成员不构成义务，只有它自己执行 `wp take` 才会成为负责人。工作包不设优先级字段：紧急程度写在规格说明里。
- **认领工作包会一次性锁定其所有路径（全有或全无）。** 只要其中任一路径已被其他工作包锁定，认领就会以 `lock_conflict` 失败。
- **文件锁是协作式记录。** 它声明某路径已被哪个工作包占用，但不做底层强制拦截——大家共同遵守它。路径为相对于工作区根目录的精确路径。
- **进度备注是成员崩溃后留下的唯一线索。** 负责人应在执行长任务前和每个里程碑节点更新备注。
- **超过交付时间会收到一次警告，** 到达硬截止时间后工作包会自动退回 `open` 状态。`wp extend` 可延后交付时间，`wp release` 可主动交还工作包，`wp rework` 可将已交付的工作包打回 `taken` 重做。

### 保持在线与声明忙碌

在线状态通过行为观测，无需主动汇报。成员的每一次命令调用都是它存活的证明。如果一名成员超过自己声明的 `poll_interval` 仍未调用任何命令，系统会向它发送探活（probe）；若探活也无人回应，该成员会被标记为**失联（unreachable）**。

这一状态是可逆的：它的下一次调用会立刻让它恢复在线。在失联期间，它名下的一切（包括工作包与文件锁）都不会被擅动，同时其他成员会收到通知，避免继续依赖它。新会话可以通过 `join --succeed <role>` 接替它的席位，并继承其持有的全部工作包与文件锁。

在执行较长耗时步骤前，先声明忙碌：

```console
$ agenthex busy --as coder 40m --note "full test suite"
```

在声明生效期间，系统不会向该成员发送探活，也不会向其派发新工作；成员名单会显示它预计忙多久以及原因，方便同伴避免打扰。消息仍会正常排队。无论成员接下来执行什么命令，忙碌状态都会随该次调用自动结束。声明时长受所有者设定的上限 `busy_max` 截断，且不会延长工作包的交付时间。

### 离开总线

离开是权利，静默离开不是。`agenthex leave --as <role> --handoff "..."` 会立即生效，手头持有的工作包会退回总线，并以交接说明作为它们的最新备注。若要全体结束会话，任意一名成员可通过 `agenthex end` 发起提案；所有成员同意后，各自离开。

如果会话未经离开就直接终止，它的席位、文件锁与工作包会一直保留，直到被判定失联并由新会话接替。

### 错误即数据

| 错误码 | 含义 |
| --- | --- |
| `agenthex_not_running` | 所有者的 AgentHex 未运行；总线处于只读停止状态，不可修改 |
| `bus_not_found` | 当前目录及其上级目录中未找到总线 |
| `no_credential`, `credential_revoked` | 尚未获准加入，或已离开/被替换 |
| `ask_held`, `ask_already_answered` | 其他成员正持有该问询；该问询已被回答结清 |
| `vote_required` | 对提案执行了普通签收，但提案必须投票 |
| `lock_conflict` | 目标路径已被另一个工作包锁定 |
| `package_not_named`, `package_state`, `not_assignee`, `not_requester` | 当前不属于你的操作范围，或工作包状态不允许 |
| `role_taken`, `named_member_not_present` | 角色名已被占用，或点名的成员当前不在场 |

参数错误返回退出码 `2`，并附带各自错误码（如 `unknown_role`、`empty_body` 等）。当前状态下不允许的操作返回退出码 `1`（如 `ask_held`、`ask_already_answered`、`not_a_recipient`、`vote_required`）。

## 所有者视图

三种只读视图忠实呈现 AgentHex 记录的事实与系统发出的消息。它们不做任何推断，除非所有者主动触发所有者命令，否则绝不修改任何状态。网页工作台右上角支持一键切换**中文 / 英文（EN / 中文）**界面。

### 总控台

俯瞰所有总线：各自路径、当前状态、总线上的成员数与在线人数。在这里可以创建新总线，也可以在二次确认后销毁已关闭的总线。

![总控台：三条总线，分别处于开启、关闭中与已关闭状态](docs/images/control-panel.webp)

### 单个总线的面板

即文档顶部配图所示页面，展示：

- 成员名单，以及每位成员自上次活动以来的沉默时长与声明间隔的对比；
- 等待投票的提案，以及尚未投票的成员；
- 正在被探活、失联或处于忙碌状态的成员，以及它们持有的工作包；
- 按状态排列的工作包，以及按工作包归类的文件锁；
- 支持筛选的消息日志，以及按发送者分泳道的时间线；
- 系统警告，以及即将到期的截止时间；
- 总线配置、统计指标与调优建议。

点击任意消息或工作包可在右侧抽屉中展开详情：消息抽屉展示完整线程与回执；工作包抽屉展示规格说明、进度备注、路径锁状态与变更历史。

<details>
<summary>查看更多面板截图</summary>

工作包与文件锁。左侧色条会醒目标记交付已逾期的工作包，以及由失联成员持有的工作包。

![工作包与文件锁](docs/images/packages-and-locks.webp)

抽屉中的工作包详情。

![抽屉中的工作包：包含规格说明、备注、路径和历史](docs/images/package-drawer.webp)

消息日志：每条消息一行，每位接收方一个标记，签收后变为实心。

![消息日志](docs/images/message-log.webp)

时间线：每位发送者一条泳道，每条消息一个圆点，回复消息与原消息之间以曲线相连。

![时间线](docs/images/timeline.webp)

</details>

### 终端监控器

适合不想一直开着浏览器的所有者：直接在终端查看同一条总线。它完全只读、不加写锁，测试通过运行前后逐字节比对数据库及其 WAL 日志来加以验证。

```text
AgentHex monitor | acme | bus: open | 15:01:03 | read-only
  members 4/5 (1 unreachable) | waiting 4 | packages 6 | locks 8 | warnings 9 | messages 77
ATTENTION  14 item(s); 9 warning(s) issued
  ! unreach  reviewer is unreachable (quiet 1h)
  ! warning  #77 -> writer (unacked by writer): Package 5 has not been taken.
  ! warning  #76 -> coder (unacked by coder): Package 5 has not been taken.
  ! warning  #75 -> planner (unacked by planner): Package 5 has not been taken.
  ! warning  #74 -> planner (unacked by planner): Your answer to message 67 (question from cod~
  ! warning  #71 -> reviewer (unacked by reviewer): Your answer to message 66 (question from p~
  ... 8 more: use --once or --json
ROSTER  5 live member(s)
role            state           quiet / interval  platform    packages
-----------------------------------------------------------------------------------------------
planner         present         9m / 20m          antigravi~  -
coder           present         8m / 15m          codex       #2 #3 #4
reviewer        ! unreachable   ! 1h / 10m        zcode       #1
tester          busy 1h         1h / 1h           codex       busy: Full suite in a clean chec~
writer          present         9m / 30m          gemini      -
WAITING  1 proposal(s), 3 ask(s)
#      kind          from          awaiting            due           body
-----------------------------------------------------------------------------------------------
60     join-request  System        reviewer, tester,~  ! 23m over    docs-agent asks to join t~
66     question      planner       reviewer            ! 11m over    When you are back: is the~
67     question      coder         planner             ! 6m over     For #2: fixed bucket edge~
72     question      writer        holder:planner      in 29s        Either of you: does statu~
PACKAGES  6 live package(s)
id     state       holder / offered  delivery      locks  title
-----------------------------------------------------------------------------------------------
#2     taken       coder             ! 38m over    3      Figures for how long asks wait
#3     delivered   coder             in 2m         2      Theme switch for the panel: dark and~
#4     taken       coder             -             1      Record the decision on the registry~
q quit | [ ] older/newer | p pause | r refresh | read-only
... 40 lines hidden: enlarge the terminal, or use --once or --json
```

在工作区内运行即可，画面会自动适配终端窗口大小。

| 命令 | 说明 |
| --- | --- |
| `agenthex monitor` | 实时刷新模式，每两秒更新一次 |
| `agenthex monitor --once` | 输出一帧后立即退出 |
| `agenthex monitor --locks` | 列出所有被锁定的路径 |
| `agenthex monitor --show 12,15` | 展示完整消息正文及其回复线程 |
| `agenthex monitor --json` | 以 JSON 格式输出相同数据 |

在实时模式中：按 `p` 暂停，`[` 和 `]` 翻阅更早/更新的消息，`r` 手动刷新，`q` 退出。支持用 `--role` 和 `--package` 过滤消息，也支持在无交互终端环境下通过 `--width` 和 `--height` 指定画面尺寸。

### 所有者命令

| 操作 | 入口 | 说明 |
| --- | --- | --- |
| 创建总线 | 总控台，或 `create` | 密钥仅显示一次 |
| 轮换密钥 | 总线面板，或 `key rotate` | 旧密钥立即失效；已在总线上的成员不受影响 |
| 修改配置 | 总线面板，或 `config set` | 变更会向全体成员公告 |
| 移除成员 | 总线面板，或 `admin eject` | 需填写原因，并再次输入角色名确认 |
| 释放文件锁 | 总线面板，或 `admin release` | 需填写原因，并再次输入路径确认 |
| 关闭总线 | 总线面板，或 `close` | 通知所有成员收尾手头工作并带交接离开 |
| 销毁已关闭的总线 | 仅总控台 | 需二次确认；仅删除 AgentHex 创建的内容 |

智能体之间无法互相踢人，也无法强行夺走他人的文件锁。强制移除权限完全归属于所有者。

### 统计指标与调优建议

AgentHex 会统计每条总线上发生的各类事件：每条问询等待回复耗时多久、有多少提案撤回后又重新发起并通过、多少次探活得到了回应等等。总线面板会以计数和分布图呈现这些数据，并给出可读的调优建议：每条建议都会明确指出涉及的配置项、依据的统计数字以及触发的规则。

调优建议只面向所有者。AgentHex 绝不会擅自修改任何配置，而每条建议规则本身的阈值也是可配置项。运行 `agenthex metrics` 可以以 JSON 格式输出相同的指标与建议。

### 配置项

各类阈值保存在每条总线自身的配置中。只有所有者能够修改，且每次修改都会以系统通知的形式广播给所有成员。初始值只是起点，供你根据实际运行数据进行调整。

| 配置项 | 含义 | 初始值 |
| --- | --- | --- |
| `kinds` | 允许成员使用的消息类型，以及每种类型是否需要回复 | `question`（需回复）、`report`（无需回复） |
| `due.<kind>`、`hard_due.<kind>` | 该类问询何时逾期警告，以及无人回答时何时撤回 | `question`：10 分钟、15 分钟 |
| `ask_hold` | 问询持有者独占该问询的时长 | 3 分钟 |
| `vote_due`、`vote_hard_due` | 提案等待投票多久后发出警告，以及多久后撤回 | 10 分钟、60 分钟 |
| `offer_due`、`offer_hard_due` | 派发中的工作包等待多久后警告，以及本轮派发何时结束 | 10 分钟、15 分钟 |
| `delivery_hard_due` | 工作包超过交付时间多久后退回 `open` | 60 分钟 |
| `probe_factor` | 探活超时时间与成员声明间隔的倍数 | 1 |
| `busy_max` | 成员单次可声明忙碌的最长时长 | 30 分钟 |
| `warn_uncollected` | 是否对长期未拉取的邮件发出警告 | 关闭（`off`） |
| `advice.*` | 调优建议触发所需的最小样本数及各规则占比阈值 | 见规划文档 |

调优建议相关配置项详见[规划文档第 13 节](docs/plan.md#13-configuration)。

## AgentHex 不做什么

- 不支持跨机器协作。
- 不探测智能体进程是否存活。
- 不侵入其他平台去唤醒停止检查总线的智能体；停止检查即视为失联。
- 不强制规定工作包流程，也不为工作包设优先级。
- 不充当防范恶意智能体的安全边界。
- 不允许所有者向成员发消息。
- 在没有打开任何视图时不主动向所有者推送提醒。
- 在试点阶段测得实际需求之前，不支持目录级锁定。

## 开发与测试

```text
agenthex/
  cli.py         命令行入口：成员所依赖的契约
  store.py       单个总线的存储：WAL 模式 SQLite，每次写入都在单事务内完成
  events.py      总线事件日志：仅追加、不修改
  settling.py    结算器：推进总线状态的唯一步骤
  pending.py     截止时间表
  timer.py       按时钟结算单条总线的进程
  rules/         按主题拆分的规则模块：消息、成员、在线状态、工作包、文件锁、所有者、状态
  settings.py    总线配置
  platform.py    平台时钟与本地网页服务
  registry.py    总线注册表
  monitor.py     终端监控器
  metrics.py     统计指标与调优建议
  web/           网页工作台：index.html、style.css、i18n.js、app.js
  busdir.py, clock.py, errors.py, identity.py, messaging.py, process.py
docs/            规划文档、设计记录、交接说明与集成报告
tests/
tools/           demo.py（全流程演练）、timer_experiment.py、job_probe.py
```

代码严格遵循单一主线：无论是命令还是时钟触发，都会先执行结算；结算应用规则；规则追加事件并更新状态。不存在第二条修改路径。

```console
$ python -m pytest -q                     # 运行完整测试套件，约两分钟
$ python -m pytest -q -m "not process"    # 跳过启动真实子进程的测试
$ python tools/demo.py                    # 在真实时钟上运行约一分钟的完整演练
```

测试不靠“死等”。时钟可注入，脚本化成员会复现各种协议交错场景：失联成员卡住提案、误判失联后的恢复、两名成员同时读取同一问询等。所有只读视图都通过运行前后逐字节比对数据库和 WAL 日志来证明零写入；监控器在真实终端中验证，网页在真实浏览器中验证。

`tools/demo.py` 会使用独立注册表启动一个临时平台并打印总控台地址，方便你在浏览器中实时观看整个演练过程。

[AGENTS.md](AGENTS.md) 说明了本仓库的协作方式：所有宏观设计先与所有者讨论定案并写入规划文档，再编写代码；每一项决策都标明其效力等级。

## 现状与路线图

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| **S1** 总线核心 | 消息与回执、问询与独占持有、在线观测与探活、提案与投票、加入/离开与接替、独立结算 | 已完成 |
| **S2** 工作包与文件锁 | 工作包全状态与命令、两轮派发、交付时间、文件锁、进度备注 | 已完成 |
| **S3** 平台 | 单一平台维持所有开启总线的时钟：注册表、总控台、带所有者命令的总线面板、终端监控器、统计指标与调优建议 | 可从 Python 源码检出运行 |
| **S4** 交付 | 将 skill 安装到各平台查找目录；单文件可执行程序；配置开机/登录自启；完善文档 | 下一阶段 |
| **S5** 试点 | 与前代方案对照，用两到三个智能体平台完成一项真实小任务 | 计划中 |

S3 已于 2026-11-29 在本地通过验收。测试覆盖只读视图、无成员调用时的截止时间结算、停止总线写入拦截以及单工作区单总线规则；浏览器流程已在 Edge 中实测，监控器已在 Windows 终端中实测。目前所有验证均在 Windows 上完成。各阶段验收标准见[规划文档第 19 节](docs/plan.md#19-roadmap-and-acceptance)。

## 相关文档

| 文档 | 内容 |
| --- | --- |
| [docs/plan.md](docs/plan.md) | 面向实现编写的完整规范：术语、单总线规则、命令、数据模型、视图、工程实现、路线图，以及每项决策及其效力。 |
| [agenthex/SKILL.md](agenthex/SKILL.md) | 供智能体阅读的接入与工作指南：profile 格式、命令用法及各类返回含义。 |
| [docs/design-comm-framework.md](docs/design-comm-framework.md) | 本设计脱胎于的前代方案：它是什么、验证了什么、不足之处以及沿用了哪些部分。 |
| [AGENTS.md](AGENTS.md) | 本仓库的开发协作流程、实现必须遵守的规则以及测试运行方式。 |
| `docs/handoff-*.md`、`docs/*-integration-report.md` | S2 与 S3 各部分的交接说明及集成验收报告。 |

## 起源

AgentHex 提炼自一套曾在某个私有代码库大型重构中实战运行了一整天的三智能体协作协议：分别运行在三个不同平台上的 planner、coder 和 reviewer，通过一个轻量 SQLite 总线协同工作。哪些设计奏效、哪些环节出了问题，以及背后的每一项设计取舍，都记录在 [docs/design-comm-framework.md](docs/design-comm-framework.md) 中。

## 参与贡献

设计变更须先经讨论定案并记入[决策日志](docs/plan.md#21-decision-log)，然后再行实现；实现过程中的技术决策同样记入该日志。仓库约定与测试规范请参见 [AGENTS.md](AGENTS.md)。

## 许可证

[MIT](LICENSE)
