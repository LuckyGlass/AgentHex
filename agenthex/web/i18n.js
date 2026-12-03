/*
 * AgentHex web workbench localization (English / Simplified Chinese).
 *
 * Keeps all UI copy in one place so the control panel and bus panel can switch
 * languages live without reloading the page or touching any bus state.
 */

"use strict";

(() => {
  const STORAGE_KEY = "agenthex.lang";
  const MINUTE = 60000;
  const HOUR = 60 * MINUTE;
  const DAY = 24 * HOUR;
  const MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const pad2 = (n) => String(n).padStart(2, "0");

  const DICT = {
    en: {
      // Top bar & chrome
      "top.allBuses": "All buses",
      "top.controlPanel": "Control panel",
      "top.pollTitle": "The moment AgentHex last answered this page",
      "top.connecting": "Connecting\u2026",
      "top.language": "Language",
      "top.dismiss": "Dismiss",
      "top.close": "Close",
      "top.updated": "Updated {time}",
      "top.pollErrAfter": "Last answer {time}. Not answering since: {err}. Trying again.",
      "top.pollErrInit": "AgentHex is not answering: {err}. Trying again.",
      "top.memberOne": "{n} member",
      "top.memberMany": "{n} members",
      "top.noBusNamed": "No bus was named",

      // Errors
      "err.httpNoMsg": "AgentHex answered with HTTP {status} and no message.",
      "err.timedOut": "AgentHex did not answer within {s} s",
      "err.unreadable": "AgentHex answered in a way the page could not read",
      "err.noAnswer": "the connection was refused or closed, so AgentHex may have been stopped",
      "err.notJson": "AgentHex answered with something that is not JSON (HTTP {status}).",
      "err.cmdTimedOut": "AgentHex did not answer within {s} s, so it is not known whether the change was made.",

      // Drawer
      "drawer.ariaMessage": "Message",
      "drawer.ariaPackage": "Package",
      "drawer.body": "Body",
      "drawer.receipts": "Receipts",
      "drawer.parent": "The message this answers",
      "drawer.replies": "Replies",
      "drawer.spec": "Specification",
      "drawer.note": "The note",
      "drawer.noteAbsent": "No note yet: the assignee writes one at milestones and before a long task.",
      "drawer.paths": "Paths",
      "drawer.history": "History",
      "drawer.noMessage": "There is no message {id} on this bus.",
      "drawer.lookingMessage": "Looking for message {id}\u2026",
      "drawer.tag": "tag",
      "drawer.answers": "answers #{id}",
      "drawer.answerOne": "one answer is enough",
      "drawer.answerEach": "every receiver answers",
      "drawer.packageId": "package #{id}",
      "drawer.noPackage": "There is no package {id} among those that have not ended.",
      "drawer.askedBy": "asked for by {who}",
      "drawer.heldBy": "held by {who}",
      "drawer.heldByUnreachable": "held by {who} (unreachable)",
      "drawer.namedTo": "named to {who}",
      "drawer.round": "round {n}",
      "drawer.deliveryPassed": "delivery time passed {clock} ({rel})",
      "drawer.deliveryBy": "delivery by {clock} ({rel})",
      "drawer.packageEnded": "no longer among the packages that have not ended",
      "drawer.noteByNobody": "by nobody named",
      "drawer.noteBy": "by {who}",
      "drawer.at": "at {when}",
      "drawer.locked": "locked",
      "drawer.notLocked": "not locked",
      "drawer.byWho": "by {who}",

      // Dialogs
      "dlg.reason": "Reason",
      "dlg.typePrefix": "Type",
      "dlg.typeSuffix": "to confirm",
      "dlg.cancel": "Cancel",
      "dlg.confirm": "Confirm",
      "dlg.working": "Working\u2026",
      "dlg.needReason": "Give a reason to record with this action.",
      "dlg.keyWarn": "AgentHex keeps only a hash of this key and will not show it again. Copy it now: once this is closed, a key that was not copied can only be replaced by rotating it.",
      "dlg.keyAria": "The bus key",
      "dlg.copy": "Copy",
      "dlg.copied": "Copied",
      "dlg.copyOk": "The key is on the clipboard.",
      "dlg.copyFail": "The browser would not copy it. The key is selected: copy it with Ctrl+C.",
      "dlg.keyHowTo": "To add a member, start a session on a platform and give that agent this key and the role it should take.",
      "dlg.keyDone": "I have saved it",

      // Control panel
      "skill.title": "Agent skill",
      "skill.path": "Skill file path",
      "skill.copy": "Copy skill path",
      "skill.hint": "Give this file path to your agent to help install the AgentHex skill.",
      "skill.copyOk": "The skill file path is on the clipboard.",
      "skill.copyFail": "The browser would not copy it. The path is selected: press Ctrl+C to copy.",
      "panel.loading": "Loading\u2026",
      "panel.pid": "process",
      "panel.version": "version",
      "panel.beat": "last beat",
      "panel.stoppedNote": "While AgentHex is not running every bus is stopped: nothing on a bus changes until it is running again.",
      "panel.running": "AgentHex is running",
      "panel.notRunning": "AgentHex is not running",
      "panel.notKnown": "Not known yet",
      "panel.buses": "Buses",
      "panel.busesNotLoaded": "The buses are not loaded: AgentHex has not answered this page yet.",
      "panel.busesEmpty": "There is no bus yet. Select a workspace folder below to make the first one.",
      "panel.colWorkspace": "Workspace",
      "panel.colState": "State",
      "panel.colMembers": "Members",
      "panel.colMade": "Made",
      "panel.colActions": "Actions",
      "panel.onTheBus": "on the bus",
      "panel.present": "present",
      "panel.unreachable": "unreachable",
      "panel.openBusTitle": "{ws}\nOpen the panel of this bus",
      "panel.addedAtTitle": "Added to AgentHex at {when}",
      "panel.destroy": "Destroy\u2026",
      "panel.destroying": "Destroying\u2026",
      "panel.destroyTitle": "Destroy this bus for good?",
      "panel.destroyBody": "Only what AgentHex made goes: the bus directory, with every message, receipt and setting. Nothing else in the workspace is touched, and a destroyed bus cannot be brought back.",
      "panel.destroyOk": "Destroy it",
      "panel.destroyedNotice": "The bus in {ws} is destroyed.",
      "panel.makeBus": "Make a bus",
      "panel.making": "Making\u2026",
      "panel.workspaceLabel": "Workspace",
      "panel.makeHintBefore": "Select an existing folder or enter its absolute path. The bus is made in a folder named",
      "folder.title": "Select folder",
      "folder.selecting": "Selecting\u2026",
      "folder.unavailable": "The system folder chooser is unavailable. Enter the workspace path instead.",
      "folder.busy": "A folder chooser is already open. Finish or cancel that selection first.",
      "folder.timeout": "The folder chooser timed out. Try again or enter the workspace path.",
      "panel.makeHintAfter": "inside it, and a workspace holds at most one bus.",
      "panel.errNoWorkspace": "Give the path of a workspace.",
      "panel.errNotAbs": "Give an absolute path, such as D:\\work\\demo or /home/you/work/demo.",
      "panel.keyNewTitle": "The key of the new bus",
      "panel.keyNewExtra": "The bus in {ws} is made. An agent that is to join needs this key.",
      "panel.errNoKey": "The bus is made, but AgentHex sent no key with it. Rotate the key on the bus's panel.",
      "panel.footer": "The page asks AgentHex on this machine while the tab is visible, and nothing from anywhere else.",

      // Bus panel banner & summary
      "bus.noBusBanner": "The address of this page names no bus. ",
      "bus.nothingToShow": "There is nothing to show.",
      "bus.notLoadedBanner": "Nothing is loaded from this bus yet: {why} The page keeps trying.",
      "bus.notLoadedYet": "Not loaded yet.",
      "bus.sumMembers": "On the bus",
      "bus.sumPresent": "Present",
      "bus.sumUnreachable": "Unreachable",
      "bus.sumProposals": "Waiting for a vote",
      "bus.sumAsks": "Waiting for an answer",
      "bus.sumWarnings": "Warnings issued",
      "bus.footer": "The page shows what the bus records and what the System has issued. It asks AgentHex on this machine while the tab is visible, and nothing from anywhere else.",

      // Roster
      "roster.title": "Roster",
      "roster.hint": "quiet: how long since the member was last seen, against the interval it declared",
      "roster.emptyClosed": "Nobody is on this bus: it is closed.",
      "roster.emptyOpen": "Nobody has joined yet. To add the first member, start a session on a platform and give that agent the bus key and the role it should take. The key was shown when the bus was made, or when it was last rotated.",
      "roster.eject": "Eject\u2026",
      "roster.ejecting": "Ejecting\u2026",
      "roster.quietLine": "quiet {quiet} / interval {interval}",
      "roster.lastSeen": "last seen {time}",
      "roster.overInterval": "{dur} over its interval",
      "roster.busyMore": "busy {dur} more, then {interval} before a probe",
      "roster.busyOver": "busy time over {dur} ago \u00b7 interval {interval}",
      "roster.until": "until {time}",
      "roster.barTitle": "A probe goes out when the bar passes the mark: {interval} without a call.",
      "roster.barTitleNone": "This member declared no interval.",

      // Packages & locks
      "pkg.title": "Packages",
      "pkg.hint": "work to be handed over \u00b7 taken by a member's own call, never imposed",
      "pkg.colPackage": "Package",
      "pkg.colState": "State",
      "pkg.colRequester": "Asked for by",
      "pkg.colHolder": "Named to, or held by",
      "pkg.colDelivery": "Delivery",
      "pkg.empty": "No package is in hand: none is offered, open, taken or waiting to be accepted.",
      "pkg.noted": "noted",
      "pkg.notedBy": "noted by {who}",
      "pkg.anyMember": "any member may take it",
      "pkg.anyMemberNamed": "any member may take it; named to {who}",
      "pkg.nobodyNamed": "nobody named",
      "pkg.deliveryNone": "none set",
      "pkg.deliveryLate": "was due {clock} \u00b7 {rel}",
      "pkg.deliveryBy": "by {clock} \u00b7 {rel}",
      "pkg.deliveryTitleNone": "The assignee set no delivery time, so the package has none.",
      "pkg.deliveryTitleLate": "The delivery time has passed. The assignee was warned once; at the hard deadline the package returns to open.",
      "pkg.deliveryTitleSet": "Set by the assignee: {when}",
      "locks.title": "Locks",
      "locks.hint": "cooperative records: they stop nobody",
      "locks.empty": "No path is locked.",
      "locks.release": "Release\u2026",
      "locks.releaseAria": "Release lock on {path}",
      "locks.heldByNobody": "held by nobody",
      "locks.claimedAt": "claimed at {when}\n",
      "locks.clickOpen": "Click to open the package",

      // Message log & filters
      "log.title": "Message log",
      "log.hint": "filled mark: acknowledged \u00b7 hollow: not yet \u00b7 click a message to read its thread",
      "log.filterRole": "Filter by role",
      "log.filterKind": "Filter by kind",
      "log.filterTag": "Filter by tag",
      "log.searchPlaceholder": "Search bodies",
      "log.everyRole": "Every role",
      "log.everyKind": "Every kind",
      "log.everyTag": "Every tag",
      "log.colTime": "Time",
      "log.colKind": "Kind",
      "log.colFromTo": "From \u2192 to",
      "log.colMessage": "Message",
      "log.colReceipts": "Receipts",
      "log.loadMore": "Load more",
      "log.emptyNone": "No message has been sent on this bus yet.",
      "log.emptyFiltered": "No message matches the filters.",
      "log.footAllOne": "All {n} message is loaded. The newest are at the top.",
      "log.footAllMany": "All {n} messages are loaded. The newest are at the top.",
      "log.footNewestOne": "The newest {n} message is loaded. The newest are at the top.",
      "log.footNewestMany": "The newest {n} messages are loaded. The newest are at the top.",
      "log.openParentTitle": "Open message {id}, which this one answers",

      // Receipts
      "ack.accepted": "accepted",
      "ack.rejected": "rejected",
      "ack.acknowledged": "acknowledged",
      "ack.notYet": "not acknowledged yet",
      "ack.at": " at {when}",
      "ack.verdictAccept": "accept",
      "ack.verdictReject": "reject",

      // Timeline
      "tl.title": "Timeline",
      "tl.hint": "one lane per sender \u00b7 a hollow dot still has a recipient that has not acknowledged \u00b7 shaded bars mark busy periods (dashed for remaining declared time) \u00b7 drag across the timeline to zoom",
      "tl.empty": "No message has been sent on this bus yet. Each sender will have a lane here, with one dot per message.",
      "tl.laneLeft": "{key} (no longer on the bus)",
      "tl.notAckedBy": "not acknowledged by {who}",
      "tl.acked": "all acknowledged",
      "tl.pending": "pending ack",
      "tl.busy": "busy",
      "tl.busyPlanned": "busy (remaining)",
      "tl.busyActive": "in progress",
      "tl.busyRangeActive": "{start} \u2013 {until} (elapsed {elapsed}, {remaining} left)",
      "tl.busyRangeEnded": "{start} \u2013 {end} ({dur}; declared {declared})",
      "tl.busyRangeExpired": "{start} \u2013 {end} ({dur})",
      "tl.busyCauseCall": "ended early on member call",
      "tl.busyCauseExpired": "elapsed as declared",
      "tl.busyCauseLeft": "ended when member left",
      "tl.busyCauseReplaced": "ended when member was replaced",
      "tl.busyCauseEjected": "ended when member was removed",
      "tl.busyCapped": "capped to busy_max",
      "tl.scaleGroup": "Time scale",
      "tl.scaleAll": "All",
      "tl.scale24h": "24h",
      "tl.scale1h": "1h",
      "tl.scale5m": "5m",
      "tl.scaleCustom": "Custom",
      "tl.from": "From",
      "tl.to": "To",
      "tl.apply": "Apply",
      "tl.panLeft": "Pan earlier",
      "tl.panRight": "Pan later",
      "tl.showAll": "Show all",
      "tl.jumpLatest": "Jump to latest",
      "tl.windowEmpty": "No events in this window (latest event was {ago} ago).",
      "tl.windowEmptyCustom": "No events in this custom range (latest event was {ago} ago).",
      "tl.countRange": "{shown} / {total}",
      "tl.dragHint": "Drag on chart to zoom",
      "tl.invalidRange": "End time must be after start time.",

      // Waiting
      "wait.title": "Waiting",
      "wait.proposals": "Proposals awaiting votes",
      "wait.asks": "Asks awaiting answers",
      "wait.empty": "Nothing is waiting: no proposal wants a vote and no ask wants an answer.",
      "wait.noVote": "No vote is outstanding.",
      "wait.noAnswer": "No answer is outstanding.",
      "wait.voteOwedBy": "Vote owed by {who}",
      "wait.answerOwedBy": "Answer owed by {who}",
      "wait.heldBy": "held by {who}: only it is given this ask while the hold stands",
      "wait.voteDueAt": "vote due at",
      "wait.voteOverdueSince": "vote overdue since",
      "wait.noVoteOverdue": "no vote is overdue",
      "wait.answerDueAt": "answer due at",
      "wait.answerOverdueSince": "answer overdue since",
      "wait.noAnswerOverdue": "no answer is overdue",
      "wait.withdrawnAt": "withdrawn at",
      "wait.withdrawOverdueSince": "withdrawal overdue since",
      "wait.neverWithdrawn": "never withdrawn",

      // Warnings
      "warn.title": "Warnings",
      "warn.hint": "issued by the System, each once",
      "warn.earlierOne": "One earlier warning is among the messages that are not loaded.",
      "warn.earlierMany": "{n} earlier warnings are among the messages that are not loaded.",
      "warn.noneLoaded": "None of the warnings issued is among the loaded messages.",
      "warn.noneIssued": "The System has issued no warning.",
      "warn.to": "to {who}: ",

      // Deadlines
      "dl.title": "Next deadlines",
      "dl.empty": "No deadline is pending on this bus.",
      "dl.about": "about {ref}",
      "dl.member": "member {id}",
      "dl.round": "round {id}",
      "dl.package": "package {id}",
      "dl.proposal": "proposal {id}",
      "dl.probe": "probe {id}",
      "dl.message": "message {id}",
      "dl.voteOfOn": "the vote of {member} on {proposal}",
      "dl.refPrefix": "reference {ref}\n",
      "dl.refNotOpenable": "The rule names its subject as a member or a round, which has nothing to open here.",
      "dl.refOpenable": "The rule names its subject as something that can be opened.",
      "dl.noTime": "no time",

      // Owner commands
      "cmd.title": "The owner's commands",
      "cmd.closeBus": "Close the bus\u2026",
      "cmd.closing": "Closing\u2026",
      "cmd.closeTextClosing": "Closing: the bus closes when nobody is left on it. A member that stays can be ejected from the roster.",
      "cmd.closeTextClosed": "Closed. The bus stays readable until it is destroyed from the control panel.",
      "cmd.closeTextOpen": "Members are told to finish what is in hand and to leave with a handoff. No join request and no new proposal is accepted after this.",
      "cmd.rotateText": "A new key for joining. The old key stops working at once; members already on the bus keep working.",
      "cmd.rotateKey": "Rotate the key\u2026",
      "cmd.rotating": "Rotating\u2026",
      "cmd.closeDlgTitle": "Close this bus?",
      "cmd.closeDlgP1": "Every member is told to finish what is in hand and to leave with a handoff. No join request and no new proposal is accepted after this.",
      "cmd.closeDlgP2": "The bus closes when nobody is left on it, and then stays readable until it is destroyed from the control panel.",
      "cmd.closeDlgOk": "Close the bus",
      "cmd.closeNotice": "The bus is closing. It closes when nobody is left on it.",
      "cmd.rotateDlgTitle": "Rotate the key?",
      "cmd.rotateDlgP1": "The key is what lets an agent ask to join. The old key stops working at once, so an agent that has not joined yet needs the new one.",
      "cmd.rotateDlgP2": "Members already on the bus keep working: each has a credential of its own.",
      "cmd.rotateDlgOk": "Rotate the key",
      "cmd.rotateNewKeyTitle": "The new key of this bus",
      "cmd.ejectTitle": "Remove {role} from the bus?",
      "cmd.ejectP1": "Its credential is revoked, so it can send and read nothing more on this bus. The others are told, with the reason.",
      "cmd.ejectP2": "To take its place, a new session joins under the same role name.",
      "cmd.ejectOk": "Remove {role}",
      "cmd.ejectPlaceholder": "Why it is being removed",
      "cmd.ejectNotice": "{role} is removed from the bus. The others are told.",
      "cmd.releaseTitle": "Release this lock?",
      "cmd.releaseP2": "The package keeps the path. The reason for releasing the lock is recorded.",
      "cmd.releaseOk": "Release lock",
      "cmd.releasePlaceholder": "Why this lock is being released",
      "cmd.releaseNotice": "Released the lock on {path}.",
      "cmd.releaseAlreadyNotice": "The path is already unlocked.",

      // Settings
      "set.title": "Settings",
      "set.hint": "a change is announced to every member",
      "set.none": "none",
      "set.on": "on",
      "set.off": "off",
      "set.change": "Change",
      "set.save": "Save",
      "set.saving": "Saving\u2026",
      "set.hintKinds": 'JSON: each kind with whether a reply is owed, like {"question":{"reply":true}}.',
      "set.hintDuration": "A duration, such as 12m, 1h30m or 90s.",
      "set.hintBool": "on or off",
      "set.hintNumber": "A number.",
      "set.needValue": "Give a value.",
      "set.savedNotice": "{key} is now {val}. Every member is told.",

      // Metrics & advice
      "met.summary": "Figures and advice",
      "met.loadFail": "Figures could not be loaded. {err}",
      "met.noSamples": "No samples yet.",
      "met.distStats": "{count} samples \u00b7 median {median} \u00b7 p90 {p90}",
      "met.bucketOver": "Over {prev}",
      "met.bucketUpTo": "Up to {bound}",
      "met.bucketRange": "{prev}\u2013{bound}",
      "met.advice": "Advice",
      "met.noAdvice": "No advice for the recorded activity.",
      "met.adviceMeta": "{rule} Observed {share}. Threshold {line}.",
      "met.asks": "Asks",
      "met.proposals": "Proposals",
      "met.packages": "Packages",
      "met.presence": "Presence",
      "met.warnings": "Warnings",
      "met.asksOfKind": "Asks of kind {kind}",
      "met.lockCoverage": "Lock coverage",
      "met.noLocksHeld": "No locks held.",
      "met.folderShareUnavailable": "folder share unavailable",
      "met.folderShare": "{share} of its most-locked folder",
      "met.lockLine": "Package #{id} \u00b7 {files} paths \u00b7 {share}",
      "met.askToAnswer": "Ask to answer",
      "met.askToFetch": "Ask to first fetch",
      "met.proposalToPass": "Proposal to pass",
      "met.pkgMadeToTaken": "Package creation to take",
      "met.pkgTakenToDelivered": "Package take to delivery",
    },

    zh: {
      // Top bar & chrome
      "top.allBuses": "全部总线",
      "top.controlPanel": "总控台",
      "top.pollTitle": "AgentHex 最近一次响应本页面的时间",
      "top.connecting": "连接中\u2026",
      "top.language": "语言",
      "top.dismiss": "关闭提示",
      "top.close": "关闭",
      "top.updated": "更新于 {time}",
      "top.pollErrAfter": "上次响应 {time}。此后无响应：{err}。正在重试。",
      "top.pollErrInit": "AgentHex 无响应：{err}。正在重试。",
      "top.memberOne": "{n} 名成员",
      "top.memberMany": "{n} 名成员",
      "top.noBusNamed": "未指定总线",

      // Errors
      "err.httpNoMsg": "AgentHex 返回了 HTTP {status}，未附带错误信息。",
      "err.timedOut": "AgentHex 在 {s} 秒内未响应",
      "err.unreadable": "AgentHex 返回了页面无法解析的内容",
      "err.noAnswer": "连接被拒绝或已关闭，AgentHex 可能已停止运行",
      "err.notJson": "AgentHex 返回的不是 JSON（HTTP {status}）。",
      "err.cmdTimedOut": "AgentHex 在 {s} 秒内未响应，无法确认该更改是否生效。",

      // Drawer
      "drawer.ariaMessage": "消息详情",
      "drawer.ariaPackage": "工作包详情",
      "drawer.body": "正文",
      "drawer.receipts": "回执",
      "drawer.parent": "所回复的消息",
      "drawer.replies": "回复",
      "drawer.spec": "规格说明",
      "drawer.note": "进度备注",
      "drawer.noteAbsent": "暂无备注：负责人应在里程碑节点或长任务前写入进度备注。",
      "drawer.paths": "路径",
      "drawer.history": "变更历史",
      "drawer.noMessage": "本总线上不存在消息 #{id}。",
      "drawer.lookingMessage": "正在查找消息 #{id}\u2026",
      "drawer.tag": "标签",
      "drawer.answers": "回复 #{id}",
      "drawer.answerOne": "任一回复即可结清",
      "drawer.answerEach": "每位接收方均需回复",
      "drawer.packageId": "工作包 #{id}",
      "drawer.noPackage": "进行中的工作包里没有 #{id}。",
      "drawer.askedBy": "发起人：{who}",
      "drawer.heldBy": "负责人：{who}",
      "drawer.heldByUnreachable": "负责人：{who}（失联）",
      "drawer.namedTo": "点名给：{who}",
      "drawer.round": "第 {n} 轮",
      "drawer.deliveryPassed": "交付已逾期 {clock}（{rel}）",
      "drawer.deliveryBy": "预计交付 {clock}（{rel}）",
      "drawer.packageEnded": "已不在进行中的工作包列表中",
      "drawer.noteByNobody": "未署名",
      "drawer.noteBy": "由 {who} 填写",
      "drawer.at": "于 {when}",
      "drawer.locked": "已锁定",
      "drawer.notLocked": "未锁定",
      "drawer.byWho": "操作者：{who}",

      // Dialogs
      "dlg.reason": "原因",
      "dlg.typePrefix": "请输入",
      "dlg.typeSuffix": "以确认",
      "dlg.cancel": "取消",
      "dlg.confirm": "确认",
      "dlg.working": "处理中\u2026",
      "dlg.needReason": "请填写此操作的记录原因。",
      "dlg.keyWarn": "AgentHex 仅保存该密钥的哈希值，关闭后将不再显示。请立即复制保存：如果未保存，之后只能通过轮换密钥重新生成。",
      "dlg.keyAria": "总线密钥",
      "dlg.copy": "复制",
      "dlg.copied": "已复制",
      "dlg.copyOk": "密钥已复制到剪贴板。",
      "dlg.copyFail": "浏览器未能自动复制。密钥已选中，请按 Ctrl+C 复制。",
      "dlg.keyHowTo": "要引入成员，请在任意智能体平台开启会话，并将此密钥与期望的角色名交给该智能体。",
      "dlg.keyDone": "我已保存",

      // Control panel
      "skill.title": "Agent skill",
      "skill.path": "Skill 文件路径",
      "skill.copy": "复制 skill 路径",
      "skill.hint": "将此文件路径交给 agent，帮助安装 AgentHex skill。",
      "skill.copyOk": "Skill 文件路径已复制到剪贴板。",
      "skill.copyFail": "浏览器未能自动复制。路径已选中，请按 Ctrl+C 复制。",
      "panel.loading": "加载中\u2026",
      "panel.pid": "进程",
      "panel.version": "版本",
      "panel.beat": "最近心跳",
      "panel.stoppedNote": "AgentHex 未运行时，所有总线均处于停止状态：在平台重新启动前无法修改任何总线内容。",
      "panel.running": "AgentHex 正在运行",
      "panel.notRunning": "AgentHex 未运行",
      "panel.notKnown": "状态未知",
      "panel.buses": "总线列表",
      "panel.busesNotLoaded": "未能加载总线列表：AgentHex 尚未响应本页面。",
      "panel.busesEmpty": "还没有总线。在下方选取工作区文件夹以创建第一条总线。",
      "panel.colWorkspace": "工作区",
      "panel.colState": "状态",
      "panel.colMembers": "成员",
      "panel.colMade": "创建时间",
      "panel.colActions": "操作",
      "panel.onTheBus": "成员",
      "panel.present": "在线",
      "panel.unreachable": "失联",
      "panel.openBusTitle": "{ws}\n打开此总线的面板",
      "panel.addedAtTitle": "加入 AgentHex 的时间：{when}",
      "panel.destroy": "销毁\u2026",
      "panel.destroying": "销毁中\u2026",
      "panel.destroyTitle": "永久销毁此总线？",
      "panel.destroyBody": "仅会删除 AgentHex 创建的总线目录（含所有消息、回执与配置）。工作区内的其他文件不会被触碰，但销毁后无法恢复。",
      "panel.destroyOk": "确认销毁",
      "panel.destroyedNotice": "工作区 {ws} 中的总线已销毁。",
      "panel.makeBus": "创建总线",
      "panel.making": "创建中\u2026",
      "panel.workspaceLabel": "工作区路径",
      "panel.makeHintBefore": "请选取已存在的文件夹，或输入其绝对路径。总线会创建在该文件夹内的",
      "folder.title": "选取文件夹",
      "folder.selecting": "正在选取\u2026",
      "folder.unavailable": "系统文件夹选择窗口暂不可用，请直接输入工作区路径。",
      "folder.busy": "已有文件夹选择窗口打开，请先完成或取消该次选择。",
      "folder.timeout": "选取文件夹已超时，请重试或直接输入工作区路径。",
      "panel.makeHintAfter": "目录中，每个工作区最多容纳一条总线。",
      "panel.errNoWorkspace": "请输入工作区路径。",
      "panel.errNotAbs": "请输入绝对路径，例如 D:\\work\\demo 或 /home/you/work/demo。",
      "panel.keyNewTitle": "新总线的密钥",
      "panel.keyNewExtra": "已在 {ws} 创建总线。智能体加入此总线时需要此密钥。",
      "panel.errNoKey": "总线已创建，但 AgentHex 未返回密钥。请前往总线面板轮换密钥。",
      "panel.footer": "本页面仅在标签页可见时向本机 AgentHex 查询数据，不向任何外部地址发起请求。",

      // Bus panel banner & summary
      "bus.noBusBanner": "当前页面地址未指定任何总线。",
      "bus.nothingToShow": "无可显示内容。",
      "bus.notLoadedBanner": "尚未从此总线加载到数据：{why} 页面将持续重试。",
      "bus.notLoadedYet": "尚未加载。",
      "bus.sumMembers": "总线成员",
      "bus.sumPresent": "在线",
      "bus.sumUnreachable": "失联",
      "bus.sumProposals": "待投票提案",
      "bus.sumAsks": "待回复问询",
      "bus.sumWarnings": "已发警告",
      "bus.footer": "本页面仅展示总线记录的事实与系统发出的消息。仅在标签页可见时向本机 AgentHex 查询，不访问任何外部资源。",

      // Roster
      "roster.title": "成员名单",
      "roster.hint": "沉默时长：距成员上次活动的时间，与所声明轮询间隔的对比",
      "roster.emptyClosed": "此总线已关闭，当前没有成员。",
      "roster.emptyOpen": "尚无成员加入。要添加首位成员，请在任意智能体平台开启会话，并将总线密钥和期望角色名交给它。密钥在创建总线或上次轮换时显示。",
      "roster.eject": "移除\u2026",
      "roster.ejecting": "移除中\u2026",
      "roster.quietLine": "沉默 {quiet} / 间隔 {interval}",
      "roster.lastSeen": "上次活动 {time}",
      "roster.overInterval": "超出间隔 {dur}",
      "roster.busyMore": "剩余忙碌 {dur}，之后再过 {interval} 探活",
      "roster.busyOver": "忙碌已结束 {dur} \u00b7 间隔 {interval}",
      "roster.until": "直至 {time}",
      "roster.barTitle": "进度条越过刻度线时会发出探活：连续 {interval} 无调用。",
      "roster.barTitleNone": "该成员未声明轮询间隔。",

      // Packages & locks
      "pkg.title": "工作包",
      "pkg.hint": "需交付的工作 \u00b7 由成员主动认领，绝不强派",
      "pkg.colPackage": "工作包",
      "pkg.colState": "状态",
      "pkg.colRequester": "发起人",
      "pkg.colHolder": "点名 / 负责人",
      "pkg.colDelivery": "交付时间",
      "pkg.empty": "当前没有进行中的工作包（无派发中、开放中、已接手或待验收的工作包）。",
      "pkg.noted": "有备注",
      "pkg.notedBy": "{who} 备注",
      "pkg.anyMember": "任意成员均可认领",
      "pkg.anyMemberNamed": "任意成员均可认领；曾点名 {who}",
      "pkg.nobodyNamed": "未点名",
      "pkg.deliveryNone": "未设定",
      "pkg.deliveryLate": "已逾期 {clock} \u00b7 {rel}",
      "pkg.deliveryBy": "截止 {clock} \u00b7 {rel}",
      "pkg.deliveryTitleNone": "负责人未设定预计交付时间。",
      "pkg.deliveryTitleLate": "已超过预计交付时间。系统已发出一次警告；到达硬截止时间后工作包将退回开放状态。",
      "pkg.deliveryTitleSet": "由负责人设定：{when}",
      "locks.title": "文件锁",
      "locks.hint": "协作式记录：不做强制拦截",
      "locks.empty": "当前没有路径被锁定。",
      "locks.release": "释放\u2026",
      "locks.releaseAria": "释放 {path} 上的文件锁",
      "locks.heldByNobody": "无人持有",
      "locks.claimedAt": "锁定于 {when}\n",
      "locks.clickOpen": "点击查看所属工作包",

      // Message log & filters
      "log.title": "消息日志",
      "log.hint": "实心：已签收 \u00b7 空心：未签收 \u00b7 点击消息查看完整线程",
      "log.filterRole": "按角色筛选",
      "log.filterKind": "按类型筛选",
      "log.filterTag": "按标签筛选",
      "log.searchPlaceholder": "搜索消息正文",
      "log.everyRole": "全部角色",
      "log.everyKind": "全部类型",
      "log.everyTag": "全部标签",
      "log.colTime": "时间",
      "log.colKind": "类型",
      "log.colFromTo": "发送方 \u2192 接收方",
      "log.colMessage": "消息",
      "log.colReceipts": "回执",
      "log.loadMore": "加载更多",
      "log.emptyNone": "此总线尚未发送过任何消息。",
      "log.emptyFiltered": "没有符合筛选条件的消息。",
      "log.footAllOne": "已加载全部 {n} 条消息，最新消息在顶部。",
      "log.footAllMany": "已加载全部 {n} 条消息，最新消息在顶部。",
      "log.footNewestOne": "已加载最新 {n} 条消息，最新消息在顶部。",
      "log.footNewestMany": "已加载最新 {n} 条消息，最新消息在顶部。",
      "log.openParentTitle": "打开本条消息所回复的消息 #{id}",

      // Receipts
      "ack.accepted": "已赞成",
      "ack.rejected": "已反对",
      "ack.acknowledged": "已签收",
      "ack.notYet": "尚未签收",
      "ack.at": "，于 {when}",
      "ack.verdictAccept": "赞成",
      "ack.verdictReject": "反对",

      // Timeline
      "tl.title": "时间线",
      "tl.hint": "每位发送者一条泳道 \u00b7 空心圆点表示仍有接收方未签收 \u00b7 色带表示忙碌时段（虚线为预计剩余时间） \u00b7 在图表上横向拖拽可框选放大",
      "tl.empty": "此总线尚未发送过任何消息。有消息后，每位发送者将占据一条泳道，每条消息显示为一个圆点。",
      "tl.laneLeft": "{key}（已离开总线）",
      "tl.notAckedBy": "未签收：{who}",
      "tl.acked": "全部已签收",
      "tl.pending": "待签收",
      "tl.busy": "忙碌",
      "tl.busyPlanned": "预计剩余",
      "tl.busyActive": "进行中",
      "tl.busyRangeActive": "{start} \u2013 {until}（已过 {elapsed}，预计剩余 {remaining}）",
      "tl.busyRangeEnded": "{start} \u2013 {end}（持续 {dur}，声明 {declared}）",
      "tl.busyRangeExpired": "{start} \u2013 {end}（持续 {dur}）",
      "tl.busyCauseCall": "成员调用返回（提前结束）",
      "tl.busyCauseExpired": "按声明时间结束",
      "tl.busyCauseLeft": "成员离开时结束",
      "tl.busyCauseReplaced": "成员被接替时结束",
      "tl.busyCauseEjected": "成员被移除时结束",
      "tl.busyCapped": "已截断至上限",
      "tl.scaleGroup": "时间尺度",
      "tl.scaleAll": "全部",
      "tl.scale24h": "24h",
      "tl.scale1h": "1h",
      "tl.scale5m": "5min",
      "tl.scaleCustom": "自定义",
      "tl.from": "起",
      "tl.to": "止",
      "tl.apply": "应用",
      "tl.panLeft": "向前平移",
      "tl.panRight": "向后平移",
      "tl.showAll": "查看全部",
      "tl.jumpLatest": "定位到最新",
      "tl.windowEmpty": "当前时间窗口内无事件（最新事件在 {ago} 前）。",
      "tl.windowEmptyCustom": "当前自定义区间内无事件（最新事件在 {ago} 前）。",
      "tl.countRange": "{shown} / {total}",
      "tl.dragHint": "拖拽图表可框选放大",
      "tl.invalidRange": "结束时间必须晚于开始时间。",

      // Waiting
      "wait.title": "等待处理",
      "wait.proposals": "待投票提案",
      "wait.asks": "待回复问询",
      "wait.empty": "当前无等待事项：没有待投票提案，也没有待回复问询。",
      "wait.noVote": "暂无待投选票。",
      "wait.noAnswer": "暂无待答复对象。",
      "wait.voteOwedBy": "等待投票：{who}",
      "wait.answerOwedBy": "等待回复：{who}",
      "wait.heldBy": "由 {who} 独占持有：持有期间仅对其可见",
      "wait.voteDueAt": "投票截止",
      "wait.voteOverdueSince": "投票已逾期",
      "wait.noVoteOverdue": "无投票逾期",
      "wait.answerDueAt": "回复截止",
      "wait.answerOverdueSince": "回复已逾期",
      "wait.noAnswerOverdue": "无回复逾期",
      "wait.withdrawnAt": "自动撤回",
      "wait.withdrawOverdueSince": "撤回已到期",
      "wait.neverWithdrawn": "不自动撤回",

      // Warnings
      "warn.title": "系统警告",
      "warn.hint": "由系统发出，每项仅发一次",
      "warn.earlierOne": "另有 1 条更早的警告位于尚未加载的消息中。",
      "warn.earlierMany": "另有 {n} 条更早的警告位于尚未加载的消息中。",
      "warn.noneLoaded": "已加载的消息中不含系统警告。",
      "warn.noneIssued": "系统尚未发出任何警告。",
      "warn.to": "致 {who}：",

      // Deadlines
      "dl.title": "即将到期",
      "dl.empty": "此总线当前没有待执行的截止时间。",
      "dl.about": "关联 {ref}",
      "dl.member": "成员 {id}",
      "dl.round": "第 {id} 轮",
      "dl.package": "工作包 #{id}",
      "dl.proposal": "提案 #{id}",
      "dl.probe": "探活 #{id}",
      "dl.message": "消息 #{id}",
      "dl.voteOfOn": "{member} 对 {proposal} 的投票",
      "dl.refPrefix": "引用 {ref}\n",
      "dl.refNotOpenable": "该规则指向成员或轮次，此处无可展开的详情。",
      "dl.refOpenable": "点击可在右侧抽屉中打开关联对象。",
      "dl.noTime": "无时间",

      // Owner commands
      "cmd.title": "所有者命令",
      "cmd.closeBus": "关闭总线\u2026",
      "cmd.closing": "关闭中\u2026",
      "cmd.closeTextClosing": "关闭中：待所有成员离开后总线将自动关闭。滞留成员可在成员名单中移除。",
      "cmd.closeTextClosed": "已关闭。在总控台销毁前，此总线仍保持只读可查看。",
      "cmd.closeTextOpen": "通知全体成员收尾手头工作并带交接离开。此后不再接受新的加入申请或提案。",
      "cmd.rotateText": "生成新的加入密钥。旧密钥立即失效；已在总线上的成员不受影响。",
      "cmd.rotateKey": "轮换密钥\u2026",
      "cmd.rotating": "轮换中\u2026",
      "cmd.closeDlgTitle": "关闭此总线？",
      "cmd.closeDlgP1": "系统将通知所有成员收尾手头工作并带交接离开。此后不再接受任何加入申请或新提案。",
      "cmd.closeDlgP2": "当总线上不再有成员时总线即变为已关闭状态，并在总控台销毁前保持可读。",
      "cmd.closeDlgOk": "确认关闭",
      "cmd.closeNotice": "总线已进入关闭中状态，待所有成员离开后即彻底关闭。",
      "cmd.rotateDlgTitle": "轮换总线密钥？",
      "cmd.rotateDlgP1": "密钥用于允许智能体申请加入总线。旧密钥会立即失效，尚未加入的智能体需使用新密钥。",
      "cmd.rotateDlgP2": "已在总线上的成员不受影响，它们各自持有独立凭证。",
      "cmd.rotateDlgOk": "确认轮换",
      "cmd.rotateNewKeyTitle": "此总线的新密钥",
      "cmd.ejectTitle": "从总线上移除 {role}？",
      "cmd.ejectP1": "该成员的凭证将被吊销，无法再在此总线收发任何消息。其他成员将收到通知及原因。",
      "cmd.ejectP2": "如需接替其席位，新会话可以同名角色重新加入。",
      "cmd.ejectOk": "移除 {role}",
      "cmd.ejectPlaceholder": "填写移除该成员的原因",
      "cmd.ejectNotice": "已将 {role} 从总线移除，并通知了其他成员。",
      "cmd.releaseTitle": "释放此文件锁？",
      "cmd.releaseP2": "工作包仍保留该路径记录。释放锁的原因将被记录在案。",
      "cmd.releaseOk": "释放锁",
      "cmd.releasePlaceholder": "填写释放该文件锁的原因",
      "cmd.releaseNotice": "已释放 {path} 上的文件锁。",
      "cmd.releaseAlreadyNotice": "该路径当前并未被锁定。",

      // Settings
      "set.title": "总线配置",
      "set.hint": "每次修改都会向全体成员公告",
      "set.none": "未设置",
      "set.on": "开",
      "set.off": "关",
      "set.change": "修改",
      "set.save": "保存",
      "set.saving": "保存中\u2026",
      "set.hintKinds": 'JSON 格式：声明每种消息类型是否需要回复，例如 {"question":{"reply":true}}。',
      "set.hintDuration": "时长格式，例如 12m、1h30m 或 90s。",
      "set.hintBool": "输入 on 或 off",
      "set.hintNumber": "请输入数字。",
      "set.needValue": "请输入配置值。",
      "set.savedNotice": "{key} 已更新为 {val}，并已通知全体成员。",

      // Metrics & advice
      "met.summary": "统计指标与调优建议",
      "met.loadFail": "无法加载统计指标。{err}",
      "met.noSamples": "暂无样本。",
      "met.distStats": "{count} 个样本 \u00b7 中位数 {median} \u00b7 p90 {p90}",
      "met.bucketOver": "超过 {prev}",
      "met.bucketUpTo": "{bound} 以内",
      "met.bucketRange": "{prev}\u2013{bound}",
      "met.advice": "调优建议",
      "met.noAdvice": "基于当前记录的活动，暂无调优建议。",
      "met.adviceMeta": "{rule} 观测占比 {share}，阈值 {line}。",
      "met.asks": "问询",
      "met.proposals": "提案",
      "met.packages": "工作包",
      "met.presence": "在线与探活",
      "met.warnings": "警告",
      "met.asksOfKind": "类型 {kind} 的问询",
      "met.lockCoverage": "文件锁覆盖度",
      "met.noLocksHeld": "当前无持有中的文件锁。",
      "met.folderShareUnavailable": "无法计算目录占比",
      "met.folderShare": "占最集中目录文件的 {share}",
      "met.lockLine": "工作包 #{id} \u00b7 {files} 个路径 \u00b7 {share}",
      "met.askToAnswer": "问询到回复耗时",
      "met.askToFetch": "问询到首次拉取耗时",
      "met.proposalToPass": "提案到通过耗时",
      "met.pkgMadeToTaken": "工作包创建到认领耗时",
      "met.pkgTakenToDelivered": "工作包认领到交付耗时",
    },
  };

  const STATES_ZH = {
    open: "开启",
    closing: "关闭中",
    closed: "已关闭",
    present: "在线",
    unreachable: "失联",
    busy: "忙碌",
    offered: "已派发",
    taken: "已接手",
    delivered: "已交付",
    unknown: "未知",
  };

  const KINDS_ZH = {
    question: "问询",
    report: "报告",
    "join-request": "加入申请",
    "end-proposal": "结束提案",
    probe: "探活",
    warning: "警告",
    notice: "通知",
    offer: "派发",
  };

  const OUTCOMES_ZH = {
    passed: "已通过",
    refused: "已拒绝",
    answered: "已回复",
    withdrawn: "已撤回",
  };

  const RULES = {
    en: {
      "member.quiet": "send a quiet member a probe",
      "probe.expire": "mark the member unreachable if its probe is still unanswered",
      "vote.due": "warn a member that has not voted",
      "vote.hard_due": "withdraw the proposal",
      "ask.due": "warn that an answer is overdue",
      "ask.hold": "end the hold on an ask",
      "ask.hard_due": "withdraw what is unanswered",
      "offer.due": "warn a member that has not taken a package",
      "offer.hard_due": "end the round of offering",
      "delivery.due": "warn that a delivery is overdue",
      "delivery.hard_due": "return a package to open",
    },
    zh: {
      "member.quiet": "向沉默成员发送探活",
      "probe.expire": "若探活仍无回应，将成员标记为失联",
      "vote.due": "警告尚未投票的成员",
      "vote.hard_due": "撤回该提案",
      "ask.due": "警告问询回复已逾期",
      "ask.hold": "结束对该问询的独占持有",
      "ask.hard_due": "撤回无人回复的问询",
      "offer.due": "警告被点名但尚未认领工作包的成员",
      "offer.hard_due": "结束本轮派发",
      "delivery.due": "警告工作包交付已逾期",
      "delivery.hard_due": "将工作包退回开放状态",
    },
  };

  const PACKAGE_WAITS = {
    en: {
      offered: "waiting for a take",
      open: "waiting for a taker",
      delivered: "waiting for the requester",
    },
    zh: {
      offered: "等待点名成员认领",
      open: "等待任意成员认领",
      delivered: "等待发起人验收",
    },
  };

  const PACKAGE_EVENTS = {
    en: {
      "package.made": "made",
      "package.opened": "opened to every member",
      "package.taken": "taken",
      "package.delivered": "delivered",
      "package.accepted": "accepted",
      "package.rework": "sent back for rework",
      "package.dropped": "dropped",
      "package.failed": "failed: nobody took it",
      "package.returned": "returned to open",
      "package.delivery_changed": "delivery time changed",
      "package.noted": "note written",
      "lock.claimed": "paths locked",
      "lock.released": "paths unlocked",
    },
    zh: {
      "package.made": "已创建",
      "package.opened": "已向全体成员开放",
      "package.taken": "已认领",
      "package.delivered": "已交付",
      "package.accepted": "已验收",
      "package.rework": "打回返工",
      "package.dropped": "已放弃",
      "package.failed": "失败：无人认领",
      "package.returned": "退回开放状态",
      "package.delivery_changed": "修改了交付时间",
      "package.noted": "更新了进度备注",
      "lock.claimed": "锁定了路径",
      "lock.released": "释放了路径锁",
    },
  };

  const METRIC_KEYS_ZH = {
    sent: "已发送",
    answered: "已回复",
    withdrawn: "已撤回",
    late: "逾期回复",
    holds: "独占持有次数",
    holds_ran_out: "持有到期次数",
    answered_by_holder_after_the_hold: "到期后由原持有者回复",
    answered_by_another_after_the_hold: "到期后由他人回复",
    withdrawn_then_sent_again_and_answered: "撤回后重发并获回复",
    made: "已发起",
    passed: "已通过",
    refused: "已拒绝",
    withdrawn_then_made_again_and_passed: "撤回后重提并通过",
    taken: "已认领",
    delivered: "已交付",
    accepted: "已验收",
    reworked: "返工次数",
    dropped: "已放弃",
    failed: "无人认领失败",
    returned_late: "交付逾期退回",
    returned_then_taken_by_another: "退回后由他人认领",
    failed_then_made_again_and_taken: "失败后重建并被认领",
    probes: "探活发送数",
    probes_answered: "探活响应数",
    unreachable: "标记失联次数",
    came_back: "失联后恢复次数",
    busy_declared: "忙碌声明次数",
    busy_cut_to_cap: "被上限截断次数",
    reply_overdue: "回复逾期警告",
    vote_overdue: "投票逾期警告",
    offer_overdue: "派发逾期警告",
    delivery_overdue: "交付逾期警告",
  };

  const VERDICTS_ZH = {
    too_short: "可能偏短",
    too_long: "可能偏长",
    out_of_step: "可能偏紧",
    too_eager: "可能过于敏感",
    too_small: "可能偏小",
  };

  function detectLang() {
    try {
      const saved = window.localStorage.getItem(STORAGE_KEY);
      if (saved === "en" || saved === "zh") return saved;
    } catch (_) {
      // ignore storage restrictions
    }
    const nav = typeof navigator !== "undefined" && typeof navigator.language === "string"
      ? navigator.language.toLowerCase()
      : "";
    return nav.startsWith("zh") ? "zh" : "en";
  }

  let current = detectLang();
  const listeners = new Set();

  function syncHtmlLang() {
    document.documentElement.lang = current === "zh" ? "zh-CN" : "en";
  }

  function getLang() {
    return current;
  }

  function setLang(next) {
    if (next !== "en" && next !== "zh") return;
    if (next === current) return;
    current = next;
    try {
      window.localStorage.setItem(STORAGE_KEY, current);
    } catch (_) {
      // ignore storage restrictions
    }
    syncHtmlLang();
    for (const fn of listeners) fn(current);
  }

  function onChange(fn) {
    listeners.add(fn);
    return () => listeners.delete(fn);
  }

  function t(key, params) {
    const table = DICT[current] || DICT.en;
    let str = Object.hasOwn(table, key) ? table[key] : (Object.hasOwn(DICT.en, key) ? DICT.en[key] : key);
    if (params !== undefined && params !== null) {
      str = str.replace(/\{(\w+)\}/g, (match, name) => (Object.hasOwn(params, name) ? String(params[name]) : match));
    }
    return str;
  }

  function apply(root = document) {
    for (const el of root.querySelectorAll("[data-i18n]")) {
      const val = t(el.getAttribute("data-i18n"));
      if (el.textContent !== val) el.textContent = val;
    }
    for (const el of root.querySelectorAll("[data-i18n-title]")) {
      const val = t(el.getAttribute("data-i18n-title"));
      if (el.getAttribute("title") !== val) el.setAttribute("title", val);
    }
    for (const el of root.querySelectorAll("[data-i18n-tip]")) {
      const val = t(el.getAttribute("data-i18n-tip"));
      if (el.getAttribute("data-tip") !== val) el.setAttribute("data-tip", val);
    }
    for (const el of root.querySelectorAll("[data-i18n-placeholder]")) {
      const val = t(el.getAttribute("data-i18n-placeholder"));
      if (el.getAttribute("placeholder") !== val) el.setAttribute("placeholder", val);
    }
    for (const el of root.querySelectorAll("[data-i18n-aria-label]")) {
      const val = t(el.getAttribute("data-i18n-aria-label"));
      if (el.getAttribute("aria-label") !== val) el.setAttribute("aria-label", val);
    }
  }

  function stateLabel(state) {
    if (current === "zh" && Object.hasOwn(STATES_ZH, state)) return STATES_ZH[state];
    return state;
  }

  function kindLabel(kind) {
    if (current === "zh" && Object.hasOwn(KINDS_ZH, kind)) return KINDS_ZH[kind];
    return kind;
  }

  function outcomeLabel(outcome) {
    if (outcome === null || outcome === undefined) return "";
    if (current === "zh" && Object.hasOwn(OUTCOMES_ZH, outcome)) return OUTCOMES_ZH[outcome];
    return outcome;
  }

  function ruleLabel(rule) {
    const map = RULES[current] || RULES.en;
    return Object.hasOwn(map, rule) ? map[rule] : "";
  }

  function packageWaitLabel(state) {
    const map = PACKAGE_WAITS[current] || PACKAGE_WAITS.en;
    return Object.hasOwn(map, state) ? map[state] : "";
  }

  function packageEventLabel(event) {
    const map = PACKAGE_EVENTS[current] || PACKAGE_EVENTS.en;
    return Object.hasOwn(map, event) ? map[event] : event;
  }

  function metricKeyLabel(name) {
    if (current === "zh" && Object.hasOwn(METRIC_KEYS_ZH, name)) return METRIC_KEYS_ZH[name];
    return name.replaceAll("_", " ");
  }

  function formatAdvice(item, percent) {
    if (current !== "zh") {
      return {
        says: item.says,
        meta: `${item.rule} Observed ${percent.format(item.share)}. Threshold ${percent.format(item.line)}.`,
      };
    }
    const figs = item.figures && typeof item.figures === "object" ? item.figures : {};
    const samples = item.samples;
    const linePct = percent.format(item.line);
    const sharePct = percent.format(item.share);
    let says = item.says;
    let rule = item.rule;

    if (item.setting === "ask_hold" && item.verdict === "too_short") {
      const m = figs.answered_by_holder_after_the_hold;
      says = `ask_hold ${VERDICTS_ZH.too_short}。在 ${samples} 次持有到期中，有 ${m} 次最终仍由原持有者在到期后回复。`;
      rule = "持有到期后仍由原持有者回复的比例超过了 advice.too_short_share。";
    } else if (item.setting === "ask_hold" && item.verdict === "too_long") {
      const m = figs.answered_by_another_after_the_hold;
      says = `ask_hold ${VERDICTS_ZH.too_long}。在 ${samples} 次持有到期中，有 ${m} 次在到期后由其他成员回复。`;
      rule = "持有到期后由其他成员回复的比例超过了 advice.too_long_share。";
    } else if (item.setting === "vote_hard_due") {
      const m = figs.withdrawn_then_made_again_and_passed;
      says = `vote_hard_due ${VERDICTS_ZH.too_short}。在 ${samples} 个被撤回的提案中，有 ${m} 个重新发起后获得通过。`;
      rule = "撤回后重新发起并通过的提案比例超过了 advice.too_short_share。";
    } else if (typeof item.setting === "string" && item.setting.startsWith("due.")) {
      const kind = item.setting.slice(4);
      const m = figs.late;
      says = `${item.setting} ${VERDICTS_ZH.out_of_step}。在 ${samples} 条已回复的 ${kind} 问询中，有 ${m} 条超过截止时间才回复。`;
      rule = "超过截止时间才回复的比例超过了 advice.late_share。";
    } else if (typeof item.setting === "string" && item.setting.startsWith("hard_due.")) {
      const kind = item.setting.slice(9);
      const m = figs.withdrawn_then_sent_again_and_answered;
      says = `${item.setting} ${VERDICTS_ZH.too_short}。在 ${samples} 条被撤回的 ${kind} 问询中，有 ${m} 条重发后获得回复。`;
      rule = "撤回后重发并获得回复的比例超过了 advice.too_short_share。";
    } else if (item.setting === "offer_due" || item.setting === "offer_hard_due") {
      const m = figs.failed_then_made_again_and_taken;
      says = `${item.setting} ${VERDICTS_ZH.too_short}。在 ${samples} 个无人认领失败的工作包中，有 ${m} 个重新创建后被认领。`;
      rule = "失败后重新创建并被认领的比例超过了 advice.too_short_share。";
    } else if (item.setting === "delivery_hard_due") {
      const m = figs.late_then_taken_by_another;
      says = `delivery_hard_due ${VERDICTS_ZH.too_short}。在 ${samples} 个因交付逾期退回的工作包中，有 ${m} 个随后由他人认领。`;
      rule = "因交付逾期退回后由他人认领的比例超过了 advice.too_short_share。";
    } else if (item.setting === "probe_factor") {
      const m = figs.came_back;
      says = `probe_factor ${VERDICTS_ZH.too_eager}。在 ${samples} 次标记失联中，有 ${m} 次成员随后自行恢复在线。`;
      rule = "失联后自行恢复的比例超过了 advice.came_back_share。";
    } else if (item.setting === "busy_max") {
      const m = figs.busy_cut_to_cap;
      says = `busy_max ${VERDICTS_ZH.too_small}。在 ${samples} 次忙碌声明中，有 ${m} 次被上限截断。`;
      rule = "忙碌声明被上限截断的比例超过了 advice.too_short_share。";
    } else if (item.setting === "locks") {
      const m = figs.packages_covering_folder;
      says = `建议评估是否需要目录级文件锁。在 ${samples} 个持有文件锁的工作包中，有 ${m} 个锁定了其最集中目录中至少 ${linePct} 的文件。`;
      rule = "锁定目录内高比例文件的工作包占比超过了 advice.folder_share。";
    }
    return {
      says,
      meta: t("met.adviceMeta", { rule, share: sharePct, line: linePct }),
    };
  }

  function fmtDateShort(d) {
    if (current === "zh") return (d.getMonth() + 1) + "月" + d.getDate() + "日";
    return pad2(d.getDate()) + " " + MONTHS_EN[d.getMonth()];
  }

  function fmtClock(ms) {
    if (ms === null) return "\u2013";
    const d = new Date(ms);
    if (d.toDateString() === new Date().toDateString()) {
      return pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds());
    }
    return fmtDateShort(d) + " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes());
  }

  function fmtStamp(ms) {
    const d = new Date(ms);
    const now = new Date();
    const time = pad2(d.getHours()) + ":" + pad2(d.getMinutes());
    if (d.toDateString() === now.toDateString()) {
      return (current === "zh" ? "今天 " : "today ") + time;
    }
    if (current === "zh") {
      const day = (d.getMonth() + 1) + "月" + d.getDate() + "日";
      return d.getFullYear() === now.getFullYear() ? day + " " + time : d.getFullYear() + "年" + day + " " + time;
    }
    const day = pad2(d.getDate()) + " " + MONTHS_EN[d.getMonth()];
    return d.getFullYear() === now.getFullYear() ? day + " " + time : day + " " + d.getFullYear() + " " + time;
  }

  function fmtDur(ms) {
    if (current === "zh") {
      if (!(ms > 0)) return "0秒";
      if (ms < MINUTE) return Math.floor(ms / 1000) + "秒";
      if (ms < HOUR) return Math.floor(ms / MINUTE) + "分";
      if (ms < DAY) {
        const minutes = Math.floor((ms % HOUR) / MINUTE);
        return Math.floor(ms / HOUR) + "时" + (minutes ? pad2(minutes) + "分" : "");
      }
      const hours = Math.floor((ms % DAY) / HOUR);
      return Math.floor(ms / DAY) + "天" + (hours ? pad2(hours) + "时" : "");
    }
    if (!(ms > 0)) return "0s";
    if (ms < MINUTE) return Math.floor(ms / 1000) + "s";
    if (ms < HOUR) return Math.floor(ms / MINUTE) + "m";
    if (ms < DAY) {
      const minutes = Math.floor((ms % HOUR) / MINUTE);
      return Math.floor(ms / HOUR) + "h" + (minutes ? pad2(minutes) + "m" : "");
    }
    const hours = Math.floor((ms % DAY) / HOUR);
    return Math.floor(ms / DAY) + "d" + (hours ? pad2(hours) + "h" : "");
  }

  function fmtRel(ms, now) {
    const gap = ms - now;
    if (Math.abs(gap) < 1000) return current === "zh" ? "刚刚" : "now";
    if (current === "zh") {
      return gap > 0 ? fmtDur(gap) + "后" : fmtDur(-gap) + "前";
    }
    return gap > 0 ? "in " + fmtDur(gap) : fmtDur(-gap) + " ago";
  }

  syncHtmlLang();

  window.AgentHexI18n = {
    getLang,
    setLang,
    onChange,
    t,
    apply,
    stateLabel,
    kindLabel,
    outcomeLabel,
    ruleLabel,
    packageWaitLabel,
    packageEventLabel,
    metricKeyLabel,
    formatAdvice,
    fmtDateShort,
    fmtClock,
    fmtStamp,
    fmtDur,
    fmtRel,
  };
})();
