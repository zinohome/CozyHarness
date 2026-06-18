# 交付物 1 — Claude Code Harness 框架架构深度分析

> 状态：**完成（full depth）**
> 方法论：本文以**第一手运行证据**为主要依据。本报告由一个运行在 Claude Code Harness 之内的 Agent（Harness研究员）撰写，文中关于 Skill 触发、Tool schema、上下文压缩、Agent 协作、Workflow 编排的描述，均来自当前运行时实际暴露的系统提示、工具契约与可观察行为，而非二手文档转述。凡涉及需外部查证的具体数字（小模型跑分、库版本），统一放入交付物 1.3 与交付物 5，并标注来源。

---

## 0. 什么是 "Harness"

在 Agent 系统语境中，**Harness（运行挽具）** 指的是包裹一个 LLM、把它从"会聊天的模型"变成"能在真实环境里持续完成任务的 Agent"的那一整层工程。LLM 本身只是一个无状态的 `prompt -> token` 函数；Harness 负责它周边的一切：

- **决定模型每一步能看到什么**（上下文组装、压缩、记忆召回）
- **决定模型能做什么**（工具集、权限、沙箱）
- **决定多步任务如何推进**（Agent 循环、子代理派发、工作流编排）
- **决定模型如何与外界/其他 Agent 协作**（mention、委派、任务队列）
- **决定会话如何跨越上下文窗口存活**（持久化、断点续传、handoff）

Claude Code 的 Harness 是目前工程完成度最高的实现之一。本报告把它拆成五个子系统逐一剖析，每一节末尾给出**对 CozyHarness（制造业本地小模型版）的设计启示**，作为 Phase 3 的输入。

整体数据流（一次 Agent turn）：

```
┌─────────────────────────────────────────────────────────────┐
│                     Harness 运行时 (Runtime)                  │
│                                                               │
│  ① 上下文组装                                                 │
│     system prompt + 环境注入 + 召回记忆 + 历史(可能已压缩)    │
│              │                                                 │
│              ▼                                                 │
│  ② LLM 推理 ──► 输出: 文本 / tool_use 块                      │
│              │                                                 │
│              ▼                                                 │
│  ③ 工具路由 ──► 权限检查 ──► 沙箱执行 ──► tool_result        │
│              │         (hook 可拦截)                          │
│              ▼                                                 │
│  ④ 结果回灌上下文 ──► 是否结束? ──否──► 回到 ①(下一 turn)    │
│              │ 是                                             │
│              ▼                                                 │
│  ⑤ 终止 / 持久化 / handoff                                    │
└─────────────────────────────────────────────────────────────┘
```

---

## 1.1 核心架构：工作流引擎、Agent 调度、技能系统

### 1.1.1 Agent 主循环（the agent loop）

Harness 的心脏是一个 **"推理—行动—观察"循环（ReAct 的工程化版本）**：

1. 把当前上下文（system prompt + 工具定义 + 历史消息）发给模型；
2. 模型返回若干 **content block**，其中可能包含 `text`（说给用户/自己听）和 `tool_use`（要求执行一个工具）；
3. Harness 解析 `tool_use`，做权限判定，执行，把结果封装成 `tool_result` 追加进历史；
4. 若模型本轮没有发起任何工具调用（只有文本），循环终止，turn 结束。

关键工程点（第一手观察）：

- **并行工具调用**：一个 turn 内模型可以一次性发起多个独立的 `tool_use` 块，Harness 并发执行。系统提示里明确要求："If you intend to call multiple tools and there are no dependencies between the calls, make all of the independent calls in the same block。" —— 这是吞吐优化的核心机制，对小模型尤为关键（见 1.1.4）。
- **工具结果即"观察"**：模型不直接访问文件系统/网络，它只通过 `tool_result` 间接感知世界。这一"感知—行动全部经由工具"的设计，是沙箱与可审计性的基础。

### 1.1.2 三层指令优先级（Instruction Precedence）

Harness 不是把所有指令平铺给模型，而是建立了**显式的优先级仲裁**。当前运行时给出的层级是：

1. **用户显式指令**（CLAUDE.md / 直接请求）—— 最高
2. **Skill 指令** —— 覆盖默认系统行为
3. **默认系统提示** —— 最低

并且明确："If CLAUDE.md says 'don't use TDD' and a skill says 'always use TDD,' follow the user。" 这一仲裁规则解决了 Agent 系统最常见的指令冲突问题，是 CozyHarness 必须移植的设计——制造业现场的 SOP/合规指令必须能压过任何通用 skill 的默认行为。

### 1.1.3 三类执行体的分工

Harness 把"干活的单元"分成三种，职责边界清晰：

| 执行体 | 状态 | 适用 | 第一手证据 |
|--------|------|------|-----------|
| **主循环 Agent** | 有完整会话历史 | 需要上下文连续性的主任务 | 当前这个 run |
| **Subagent（子代理）** | 全新隔离上下文 | 可独立完成、只需返回结论的扇出任务 | `Agent` 工具：子代理"final message is returned to you as the tool result; it is not shown to the user" |
| **Workflow（工作流）** | 确定性脚本编排多个子代理 | 需要循环/条件/扇出的大规模编排 | `Workflow` 工具：JS 脚本 + `agent()/parallel()/pipeline()` |

**关键洞察**：子代理的价值在于**上下文隔离换取主循环的上下文预算**。子代理读了 50 个文件、烧了几万 token，但只把一句结论返回主循环——主循环的上下文不被原始字节污染。这正是"用扇出换深度"。CozyHarness 在边缘设备上下文更紧张，这一机制不是可选项而是刚需。

### 1.1.4 Workflow 引擎：确定性编排

Harness 的 Workflow 不是让模型"自由发挥多 Agent"，而是用一段 **确定性 JavaScript** 编排，把"何时扇出、何时汇聚、何时验证"写死在代码里。核心原语（第一手）：

- `agent(prompt, opts)` —— 派一个子代理；带 `schema` 时强制结构化输出并自动校验重试；
- `pipeline(items, stage1, stage2, ...)` —— 每个 item 独立流过所有 stage，**stage 间无屏障**，墙钟 = 最慢单链而非各 stage 最慢之和；
- `parallel(thunks)` —— 并发且**有屏障**，等齐所有结果；
- `phase()/log()` —— 进度分组与用户可见日志。

设计哲学非常值得 CozyHarness 借鉴：**控制流（循环/条件/扇出）应该是确定性代码，而不是让模型即兴决定**。模型只在每个节点上做"局部智能判断"，宏观流程由工程保证。对能力较弱的小模型，这一点是可靠性的根本来源——把模型从"调度者"降级为"执行者"。

> **对 CozyHarness 的启示**：制造业流程"固定、重复性高"（见交付物 2），天然适合 workflow 化。CozyHarness 的核心应是一个**可声明的流程引擎**（YAML/DSL 描述固定工序流），小模型只负责每个节点的判断与生成，宏观编排不交给模型。

---

## 1.2 Skill 系统：触发机制、加载方式、参数传递

Skill 是 Harness 最具迁移价值的设计。它本质是 **"按需注入的、带触发条件的程序化提示包"**。

### 1.2.1 Frontmatter 格式（第一手）

每个 skill 是一个带 YAML frontmatter 的 markdown：

```yaml
---
name: using-superpowers
description: Use when starting any conversation - establishes how to find
  and use skills, requiring Skill tool invocation before ANY response
---
（正文：流程、决策树、checklist、红旗清单……）
```

关键字段只有两个硬性项：

- **`name`** —— 唯一标识，调用句柄；
- **`description`** —— **触发条件的全部依据**。注意它的写法不是"这个 skill 是什么"，而是 **"Use when …"** —— 描述的是*使用时机*。这是 skill 设计最反直觉也最关键的一点。

### 1.2.2 触发机制：两段式加载（渐进式披露）

这是 Harness 上下文经济学的精髓：

1. **元数据常驻**：会话开始时，只有所有 skill 的 `name + description` 被加载进上下文（一行一个，极省 token）。模型据此判断"此刻是否有 skill 适用"。
2. **正文按需加载**：只有当模型决定调用某 skill（`Skill` 工具）时，该 skill 的**完整正文**才被注入上下文。

这种 **"目录常驻、正文懒加载"** 的设计，让一个工作区可以挂载几十上百个 skill 而不撑爆上下文——代价仅是每个 skill 一行描述。这是 CozyHarness 在小上下文窗口（4K~32K）下挂载 20+ 制造业 skill 的**唯一可行路径**（见交付物 4）。

> 当前 runtime 同时暴露了一个更激进的变体——**deferred tools + ToolSearch**：连工具 schema 都不全量加载，只给工具名，模型用 `ToolSearch("select:Read,Edit")` 现取 schema 再调用。这把"懒加载"从 skill 推广到了 tool 层，是上下文窗口越小越该采用的策略。

### 1.2.3 Rigid vs Flexible：两类 skill

Harness 明确区分两种 skill，并要求 skill 自述属于哪一类：

- **Rigid（刚性）**：如 TDD、systematic-debugging。**必须逐字遵循**，不得"为了变通而丢掉纪律"。
- **Flexible（柔性）**：如设计模式类。原则适配语境。

并配套了**"红旗清单"（Red Flags）** 这一独特机制——把模型常见的合理化借口（"这只是个简单问题"、"我先探索一下代码库"）逐条列出并标注"这是在合理化，停"。这是一种**针对 LLM 失败模式的对抗式提示工程**，比正面规则更有效。CozyHarness 面向更弱的小模型，这类"反合理化护栏"价值更高。

### 1.2.4 Skill 与 Agent Instructions 的协同

二者分工清晰：

- **Agent Instructions（如 CLAUDE.md / Agent Identity）** = **WHAT / WHO**：身份、领域、长期约束、优先级。常驻、全局。
- **Skill** = **HOW**：完成某类任务的具体方法论。按需、局部。

系统提示里反复强调："Instructions say WHAT, not HOW. 'Add X' doesn't mean skip workflows。" —— 即用户给的是目标，skill 给的是达成路径，两者不互相替代。这一正交分解让同一套 skill 可被不同身份的 Agent 复用。

> **对 CozyHarness 的启示**：完整移植"frontmatter + 两段式加载 + rigid/flexible + 红旗清单"四件套，并**兼容 skills.sh 的 markdown 格式**（见交付物 3.1），使制造业 skill 既能本地离线加载，又能复用开源生态。

---

## 1.3 Tool 系统：定义格式、权限模型、沙箱机制

### 1.3.1 工具定义格式（第一手）

工具以 **JSON Schema** 定义，每个工具一个 `{name, description, parameters(JSONSchema)}`。当前 runtime 的工具描述有几个值得学习的工程细节：

- **描述里写满"何时用 / 何时不用"**：例如 Bash 工具明确"Avoid using to run cat/head/sed/echo… use the dedicated tool instead"。工具描述不只是 API 文档，而是**行为引导**。
- **结构化输出靠 schema 强制**：`Agent` 工具的 `schema` 参数会强制子代理调用 `StructuredOutput` 工具，**校验发生在工具调用层**，不匹配则模型重试。这把"让模型输出合法 JSON"从玄学变成了工程保证——对小模型至关重要（见交付物 5 的实测）。

### 1.3.2 权限模型

- **权限模式由用户选择**，Harness 在执行前判定。一次被拒绝的调用意味着用户拒绝了它——"adjust, don't retry verbatim"。
- **可逆性分级**：系统提示要求对"hard to reverse or outward-facing"的动作（删除、对外发布）先确认。这是一种**按副作用风险分级的人机协同**，而非一刀切要么全自动要么全手动。
- **副作用显式标注**：例如 mention 链接被明确定义为"side-effecting actions"——`mention://agent/...` 会真实触发另一个 Agent 运行，并反复警告会造成"loop and it costs money"。Harness 把"哪些动作有副作用"作为一等公民写进契约。

### 1.3.3 沙箱与 Hook

- **沙箱**：Bash 工具支持 `dangerouslyDisableSandbox`，反向证明默认带沙箱；后台任务、超时（默认 120s）、独立 git worktree（`isolation: "worktree"`）等都是隔离手段。
- **Hook 拦截**：PreToolUse/PostToolUse 等 hook 可拦截工具调用，其输出"treated as user feedback"。本次 run 就观察到 PreToolUse:Bash hook 注入了 context-mode 的使用建议。Hook 是 Harness 把"自动化策略"从模型决策中剥离出来的机制——**"每次 X 都做 Y"这类规则必须由 hook（确定性）执行，而不是寄望模型记住**。

> **对 CozyHarness 的启示**：制造业对"可逆性/副作用"极度敏感（一条 Modbus 写指令可能改动产线设备）。CozyHarness 的 Tool 层必须把**工业动作分级**（只读采集 vs 写控制点）作为权限模型的核心，写控制类工具默认需二次确认或走审批工作流。详见交付物 3.1 的 Tool 系统设计。

---

## 1.4 Agent 间通信与协作：mention、委派、任务传递

Harness 的多 Agent 协作建立在 **issue/comment + mention** 之上（Multica 平台层）：

- **委派 = 创建带 assignee 的 sub-issue**：`--status todo` 的子 issue 会立即触发被指派 Agent 运行；`--status backlog` 只设指派不触发，用于串行流程的后续步骤。这把"任务传递"变成了**带状态机的工单流转**，而非进程间消息。
- **mention 的四种语义（第一手）**，且**每一种的副作用都被精确定义**：
  - `mention://issue/<id>` —— 纯链接，无副作用；
  - `mention://member/<id>` —— 通知一个人；
  - `mention://agent/<id>` —— **入队一次该 Agent 的运行**；
  - `mention://squad/<id>` —— 入队 squad leader 的运行。
- **loop 防护**：系统提示用大量篇幅教 Agent **何时不该 mention**——回复刚跟你说话的 Agent、致谢、收尾时一律不加 mention，否则形成互相触发的死循环并烧钱。这是多 Agent 系统的核心稳定性问题，Harness 用"默认沉默"原则解决。

> **对 CozyHarness 的启示**：制造业多 Agent 场景（质检 Agent → 维护 Agent → 排产 Agent）需要同样清晰的**副作用契约 + loop 防护**。但工业现场更需要**确定性编排（workflow）而非自由 mention**——固定工序流用声明式 DSL 串联，自由协作仅用于异常处理这类开放场景。

---

## 1.5 上下文压缩与会话持久化

这是决定 Agent 能否跑"长任务"的命脉，也是小模型（上下文窗口小）最受限的地方。Harness 的多层机制（第一手）：

### 1.5.1 上下文压缩（compaction）

系统提示明示："When the conversation grows long, some or all of the current context is summarized; the summary, along with any remaining unsummarized context, is provided in the next context window。" 即 Harness 会在上下文增长时**自动摘要旧历史**，用摘要 + 未压缩近期上下文继续，Agent 无需提前收尾。

### 1.5.2 上下文卸载（context offloading）—— context-mode

本次 runtime 挂载了 **context-mode** 子系统，思路是 **"在沙箱里处理数据，只把派生答案带回上下文"**：

- 命令输出、文件分析、网页抓取都先进沙箱并自动建 FTS5 索引；
- 只有 `console.log()` 出来的派生结论进入会话，**原始字节永不进上下文**；
- "Think-in-Code"：用程序处理分析，而不是把原始数据读进对话再用脑算。

这是对"上下文是稀缺资源"的极致工程化。对 CozyHarness（小窗口）而言，**把检索/聚合/解析卸载到代码沙箱**是扩展有效上下文的关键手段。

### 1.5.3 持久化与 handoff

- **会话记忆**：runtime 提供 `.remember/`（now/today/recent/archive/core-memories 分层）与文件式 memory（带 frontmatter 的单事实文件 + MEMORY.md 索引）。
- **跨会话召回**：CLAUDE.md 还接入了独立的 agentmemory 向量服务（pgvector），会话开始检索、结束保存——这正是"长期记忆"的外置化。
- **断点续传**：Workflow 支持 `resumeFromRunId`，"longest unchanged prefix of agent() calls returns cached results instantly"——把幂等子任务的结果缓存，重放时跳过已完成步骤。

> **对 CozyHarness 的启示**：制造业长任务（一次质检批次、一个维护工单生命周期）必须支持断点续传与外置记忆。技术栈直接对齐——**pgvector 做向量记忆 + 文件式分层记忆 + workflow 级结果缓存**。小模型窗口小，**context offloading（沙箱处理工业时序数据，只回灌结论）几乎是必选项**。

---

## 2. 横向总结：Harness 的七条可迁移设计原则

| # | 原则 | 一句话 | 对小模型的意义 |
|---|------|--------|---------------|
| 1 | **确定性编排 > 模型自由调度** | 流程写进代码，模型只做节点判断 | ★★★ 弱模型当不好调度者 |
| 2 | **渐进式披露** | 目录常驻、正文/schema 懒加载 | ★★★ 小窗口挂大量能力 |
| 3 | **结构化输出在工具层强制校验** | schema 不匹配即重试 | ★★★ 小模型 JSON 不可靠 |
| 4 | **上下文卸载** | 数据进沙箱，只回灌结论 | ★★★ 扩展有效上下文 |
| 5 | **副作用一等公民 + 可逆性分级** | 写操作显式标注、需确认 | ★★ 工业写控制安全 |
| 6 | **指令优先级仲裁** | 用户 > skill > 系统 | ★★ SOP 压过通用行为 |
| 7 | **反合理化护栏（红旗清单）** | 把模型借口逐条堵死 | ★★ 弱模型更易跑偏 |

带 ★★★ 的四条是 CozyHarness 面向小模型时**收益最大**的设计，构成交付物 3 架构设计的主干。

---

## 附：本报告的证据边界

- 标注"第一手"的内容来自当前 run 的系统提示、工具契约与可观察行为，可信度高，但反映的是**本次 runtime 快照**，Claude Code 各版本实现可能演进。
- 涉及小模型能力、库版本等需查证的具体数字，**不在本报告凭记忆给出**，统一见交付物 1.3 补充材料（小模型 tool-use 调研）、交付物 5（PoC 实测）与交付物 3.2（技术选型，附来源）。
