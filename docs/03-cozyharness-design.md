# 交付物 3 — CozyHarness 框架架构设计

> 状态：**v0.1 草案（架构与技术选型成型，含来源与实测依据；接口/DSL 细节待迭代）**
> 输入：交付物 1（Harness 七原则）、交付物 2（制造业场景）、三份 web 调研（小模型 tool-use、本地推理服务、工业协议）、交付物 5（本地实测）。

---

## 1. 设计目标与一句话定位

> **CozyHarness = 面向制造业、可完全离线运行、为小模型（≤14B）优化的确定性 Agent 运行时。**

把 Claude Code Harness 中**对小模型收益最大的四条原则**（确定性编排、渐进式披露、结构化输出强制校验、上下文卸载，见交付物 1.6 ★★★）做成本地化、Go 实现、对接工业系统的框架。

设计铁律（源自约束）：
1. **数据不出厂** → 全本地，零云依赖，模型经 Ollama/vLLM 本地推理。
2. **小模型能力有限** → 流程确定性化，模型只做节点判断；约束解码保证结构化输出。
3. **现场无 AI 专家** → 部署运维极简（Docker Compose + 1panel + 单二进制）。
4. **工业写操作高危** → 副作用分级 + 二次确认 + 审计留痕。

---

## 2. 总体架构

```
┌──────────────────────────────────────────────────────────────────┐
│                        CozyHarness Runtime (Go)                    │
│                                                                    │
│  ┌────────────┐   ┌─────────────────┐   ┌──────────────────────┐  │
│  │ Flow Engine│   │  Agent Loop      │   │  Context Manager      │ │
│  │ (确定性DSL) │──▶│  推理-行动-观察   │◀─▶│  压缩/卸载/记忆(pgvec) │ │
│  │ YAML 工序流 │   │  节点级模型判断   │   │  断点续传(run cache)   │ │
│  └────────────┘   └────────┬─────────┘   └──────────────────────┘  │
│                            │                                        │
│        ┌───────────────────┼────────────────────┐                  │
│        ▼                   ▼                    ▼                   │
│  ┌──────────┐      ┌──────────────┐     ┌────────────────┐         │
│  │ Skill 引擎│      │ Tool 引擎     │     │ Model Router    │        │
│  │ 两段式加载 │      │ 权限/副作用分级│     │ 任务复杂度→选模型│        │
│  │ rigid/flex│      │ 工业适配器    │     │ 约束解码        │        │
│  └──────────┘      └──────┬───────┘     └───────┬────────┘         │
│                           │                     │                  │
└───────────────────────────┼─────────────────────┼──────────────────┘
                            ▼                     ▼
        ┌──────────────────────────────┐  ┌──────────────────────┐
        │ 工业适配器 (Adapter)          │  │ 本地推理 (Inference)  │
        │ OPC-UA·Modbus·MES·ERP·KB     │  │ Ollama(边缘)/vLLM(中心)│
        │ gopcua / simonvetter/modbus  │  │ 原生 /api/chat tools   │
        └──────────────────────────────┘  └──────────────────────┘
```

### 核心组件职责

| 组件 | 职责 | 对应 Harness 原则 |
|------|------|------------------|
| **Flow Engine** | 用声明式 DSL 描述固定工序流，确定性编排节点 | 原则1 确定性编排 ★★★ |
| **Agent Loop** | 单节点的推理-行动-观察，模型只做局部判断 | Agent 主循环 |
| **Skill 引擎** | 两段式加载（目录常驻/正文懒加载）、rigid/flex、红旗 | 原则2 渐进式披露 ★★★ |
| **Tool 引擎** | 工具定义、权限、副作用分级、工业适配器 | 原则5 副作用分级 ★★ |
| **Model Router** | 按任务复杂度路由模型 + 约束解码 | 原则3 结构化强制 ★★★ |
| **Context Manager** | 压缩、卸载、pgvector 记忆、断点续传 | 原则4 上下文卸载 ★★★ |

---

## 3. 关键设计决策

### 3.1 Flow Engine —— 确定性编排（最核心差异点）

制造业流程"固定、重复性高"，所以 **CozyHarness 的中心不是让模型自由 ReAct，而是一个声明式流程引擎**。固定工序流用 YAML/DSL 描述，模型只在每个节点做判断/生成：

```yaml
# flow: 质检批次处理（示意）
flow: qc_batch_process
trigger: { on: inspection_batch_done }
steps:
  - id: fetch
    tool: query_inspection_result      # 确定性：直接调工具，不问模型
  - id: aggregate
    run: sandbox/aggregate_defects.py  # 确定性：代码聚合，卸载上下文
  - id: judge
    skill: quality-inspection-report   # 智能节点：模型按 SOP 判定
    model: medium                      # 路由到 7B
  - id: record
    tool: create_quality_record
    confirm: true                      # 写操作：二次确认
    on_offline: enqueue                # 降级：写本地队列
```

**为什么这是关键**：交付物 5 实测显示小模型在**多轮自由编排**下可靠性断崖（BFCL v3 多轮顶分仅 ~76%，Qwen3-8B 单轮 95%→多轮 10-22%）。把宏观流程从模型手里收回到 DSL，等于把"多轮编排"降维成"一串单轮判断"，可靠性回到小模型的舒适区。这是 CozyHarness 与 Claude Code Harness（面向强模型、允许自由编排）的**根本差异**。

### 3.2 Model Router —— 多模型路由 + 约束解码

依据三份调研：

**模型选择（已查证，附实测见交付物 5）**：
- **边缘工控机（CPU/单消费卡）**：Ollama + Qwen2.5/Qwen3 7B~14B（GGUF Q4_K_M）。
- **产线服务器（GPU）**：vLLM + Qwen3-14B/32B，高并发 + 约束解码。
- **路由策略**：只读检索类 → 小模型（3B/7B）；判定/生成类 → 中模型（7B/14B）；复杂分析 → 大模型或专用工具。

**结构化输出可靠性（这是小模型成败关键）**：
- Ollama 走**原生 `/api/chat`** 的 tools 字段，**不走 OpenAI 兼容层流式**（兼容层流式会静默丢 tool call，[ollama#12557](https://github.com/ollama/ollama/issues/12557)）。
- vLLM 用 **guided decoding（xgrammar/outlines）**，可 100% 保证合法 JSON，代价 2-15% 生成耗时（[vLLM structured outputs](https://docs.vllm.ai/en/v0.8.4/features/structured_outputs.html)）。
- llama.cpp 用 **GBNF grammar** 强约束作为边缘备选。
- **设计**：Model Router 抽象统一 `StructuredCall` 接口，底层按引擎自动选择约束机制——这是 CozyHarness 对小模型"JSON 不可靠"问题的工程兜底（对应 Harness 原则3）。

### 3.3 Skill 引擎 —— 兼容 skills.sh + 离线加载

- **格式兼容**：复用交付物 1.2 的 frontmatter（`name` + `Use when…`），可直接复用 skills.sh 生态的 markdown skill，并支持本地目录离线加载。
- **两段式加载**：目录（name+description）常驻；正文按需注入。小窗口（4K~32K）下挂 24+ skill 的唯一可行路径。
- **小模型适配**：每个 skill 声明 **Tool 白名单**收敛工具空间（实测：工具越少选对率越高）；rigid skill 配红旗清单防跑偏。

### 3.4 Tool 引擎 —— 副作用分级 + 工业适配器

**副作用三级**（工业安全核心）：
| 级别 | 示例 | 策略 |
|------|------|------|
| L0 只读 | query_*、search_* | 自动执行，小模型可独立 |
| L1 写记录 | create_quality_record、工单 | 二次确认 + 留痕 |
| L2 写控制 | Modbus 写线圈、下发指令 | 强制过 `safety-permit-guard` + 人工审批 |

**工业适配器（库已查证，见交付物 3.2/交付物 2.4）**：
- OPC-UA：`gopcua/opcua`（Go 事实标准，MIT，活跃）
- Modbus：`simonvetter/modbus`（新项目首选；`goburrow/modbus` 已停更不建议）
- MES：REST + DB 只读；ERP：OData/REST（SAP 写走 BAPI）
- 知识库：pgvector
- 可借鉴 EdgeX Foundry 南北向架构、Telegraf 采集器插件模板。

### 3.5 Context Manager —— 卸载 + 记忆 + 续传

- **上下文卸载**：工业时序/明细数据进**代码沙箱**聚合，只回灌结论（Harness context-mode 思路本地化）——小窗口扩容的关键。
- **记忆**：pgvector 向量记忆（与现有技术栈一致）+ 文件式分层记忆。
- **断点续传**：flow 级结果缓存，幂等节点重放跳过（对应 Workflow `resumeFromRunId`）——制造业长任务/断网恢复刚需。

---

## 4. 技术选型汇总（附理由）

| 层 | 选型 | 理由 | 来源 |
|----|------|------|------|
| 运行时语言 | **Go** | 单二进制、并发、与现有栈一致、工业库齐全 | 团队约定 |
| 工具链辅助 | Python | 沙箱数据处理、PoC | — |
| 边缘推理 | **Ollama** | 单二进制零调参、GGUF 量化、CPU 可跑、keep-alive 常驻 | [Ollama FAQ](https://docs.ollama.com/faq) |
| 中心推理 | **vLLM** | PagedAttention 高吞吐、约束解码 100% 合法 | [vLLM](https://docs.vllm.ai/en/stable/features/tool_calling/) |
| 模型 | **Qwen2.5/Qwen3 7B~14B** | tool-use 较强、中文好、尺寸适配边缘 | 交付物5实测 + BFCL |
| 向量存储 | **pgvector** | 与现有技术栈一致 | 团队约定 |
| OPC-UA | **gopcua/opcua** | Go 事实标准、活跃、MIT | 调研 |
| Modbus | **simonvetter/modbus** | 新、含 client+server、活跃 | 调研 |
| 部署 | **Docker Compose + 1panel** | 现场运维极简、平台规范 | CLAUDE.md |

---

## 5. 与 Claude Code Harness 的差异点（差异化设计）

| 维度 | Claude Code Harness | CozyHarness |
|------|--------------------|--------------| 
| 目标模型 | 强模型（Claude） | 小模型（≤14B 本地） |
| 编排方式 | 允许模型自由 ReAct + workflow | **以声明式 DSL 流程为中心**，模型只做节点判断 |
| 结构化输出 | schema 校验重试 | **约束解码强制**（GBNF/xgrammar）+ 校验 |
| 部署 | 云 | **全离线本地** |
| 工具 | 通用开发工具 | **工业协议适配器**（OPC-UA/Modbus/MES/ERP） |
| 副作用 | 可逆性确认 | **三级分级 + 写控制审批**（工业安全） |
| 降级 | — | **离线降级**（缓存读 + 队列写） |
| 模型路由 | 单模型为主 | **任务复杂度多模型路由** |

---

## 6. 离线降级策略（3.3）

| 故障 | 降级 |
|------|------|
| 后端 MES/ERP 断连 | 读走本地缓存；写入本地队列，恢复后补偿（skill F3） |
| 模型服务过载 | 降级到更小模型 / 排队 / 返回"请稍后" |
| 知识库不可用 | 退化为关键词匹配 + 提示人工 |
| 复杂任务小模型不确定 | 置信度低于阈值 → 转人工在环，不硬答 |

---

## 7. 实施路线（建议）

- **M1（PoC→MVP）**：Flow Engine + Skill 引擎 + Ollama 接入 + 3 个 P0 skill（SOP 检索、操作员辅助）。落地最稳的只读场景建立信任。
- **M2**：Tool 引擎副作用分级 + OPC-UA/Modbus 适配器 + 质检/工单 P1 skill + 约束解码。
- **M3**：Model Router 多模型路由 + Context Manager 卸载/记忆/续传 + 离线降级。
- **M4**：vLLM 中心节点 + 完整 24 skill 库 + 现场试点。

> 说明：本设计为 v0.1，Flow DSL 语法、Tool 接口契约、Skill 正文模板需在 M1 PoC 中固化后回写本文档。
