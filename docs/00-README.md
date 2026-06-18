# CozyHarness 研究与设计成果（YAN-72）

> 面向制造业、可完全离线运行、为本地小模型（≤14B）优化的确定性 Agent 运行时——研究与架构设计成果集。
> 任务：[YAN-72] Harness Agent 框架深度研究：面向制造业的本地小模型部署方案。

## 文档导航

| # | 文档 | 对应交付物 | 状态 |
|---|------|-----------|------|
| 01 | [Harness 框架架构深度分析](./01-harness-architecture.md) | 交付物1 研究报告 | ✅ 完成（第一手证据） |
| 02 | [制造业 AI Agent 场景与需求分析](./02-manufacturing-scenarios.md) | 交付物2 场景报告 | 🟡 v0.1 草案 |
| 03 | [CozyHarness 框架架构设计](./03-cozyharness-design.md) | 交付物3 设计文档 | 🟡 v0.1 草案 |
| 04 | [制造业 Skill 库草案（24 个）](./04-skill-library-draft.md) | 交付物4 Skill 库 | ✅ 完成（完整目录 24 ≥ 20） |
| 05 | [PoC：本地小模型 tool-use 实测](./05-poc-local-model-tooluse.md) | 交付物5 原型验证 | ✅ 完成（真实环境实测） |

配套：
- [`local_llm_inference_research.md`](../local_llm_inference_research.md) — 本地推理服务调研原文（Ollama/vLLM/llama.cpp）
- [`poc/tooluse_bench.py`](../poc/tooluse_bench.py) — PoC 测试脚本（零依赖，可在离线工控机直接运行）
- [`poc/result_3b.json`](../poc/result_3b.json) / `poc/result_7b.json` — 实测结果

## 一页结论

1. **Harness 的本质**是包裹 LLM 的工程层：决定模型每步看到什么、能做什么、如何多步推进、如何协作、如何跨窗口存活。其七条可迁移原则中，对小模型收益最大的四条是：**确定性编排、渐进式披露、结构化输出强制校验、上下文卸载**（详见 01 §2）。

2. **小模型可行性边界（实测 + 调研）**：本地小模型在**只读单工具**任务上可靠性高；在**多轮自由编排**上断崖式下降（BFCL v3 多轮顶分仅 ~76%，Qwen3-8B 单轮 95%→多轮 10-22%）。结论：**把流程编排从模型手里收回到确定性 DSL**，模型只做节点判断。

3. **CozyHarness 的核心差异**（vs Claude Code Harness）：以**声明式工序流引擎**为中心（而非自由 ReAct）、**约束解码强制结构化输出**、**全离线本地部署**、**工业协议适配器**（OPC-UA/Modbus/MES/ERP）、**副作用三级分级 + 写控制审批**、**离线降级**。

4. **技术选型**：Go 运行时 + 边缘 Ollama / 中心 vLLM + Qwen2.5/Qwen3 7B~14B + pgvector + Docker Compose/1panel。Ollama 须走**原生 `/api/chat`** 而非 OpenAI 兼容层（兼容层流式丢 tool call，ollama#12557）。

5. **PoC 关键发现**：真实环境跑通了"本地小模型 + tool use"，但首个拦路虎不是模型能力，而是**部署鲁棒性**（ollama 后端库目录权限导致 runner SIGABRT）——印证了"制造业现场无 AI 专家、部署运维是第一瓶颈"的判断。详见 05。
