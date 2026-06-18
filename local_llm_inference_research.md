# 本地 LLM 推理服务 OpenAI 兼容 & Tool Use 现状调研（2025–2026）

> 用途：制造业本地 Agent 框架技术选型。结论先行，关键能力点附来源。

## 1. Ollama

- **OpenAI 兼容端点**：稳定提供 `/v1/chat/completions`、`/v1/embeddings`、`/v1/models`，可直接复用 OpenAI SDK，支持 SSE 流式与 JSON Schema 结构化输出 [Ollama 官方](https://docs.ollama.com/api/openai-compatibility)。
- **原生 Tool Use**：`/api/chat` 的 `tools` 字段自 2025 年 5 月起完整支持流式 + tool calling，覆盖 Qwen、Llama、gpt-oss 等模型 [Ollama tool-calling 文档](https://docs.ollama.com/capabilities/tool-calling)。
- **流式 tool call 可靠性陷阱**：原生 `/api/chat` 可流式返回 tool call；但 OpenAI 兼容层在开启 streaming 时存在**静默丢弃 tool call**的已知问题，Agent 框架应优先走原生 `/api/chat` [Issue #12557](https://github.com/ollama/ollama/issues/12557)。
- **并发与 keep-alive**：`OLLAMA_NUM_PARALLEL`（默认 1）控制单模型并发；`OLLAMA_MAX_LOADED_MODELS`（默认 CPU=3 / GPU=3×卡数）支持多模型同时驻留；`OLLAMA_KEEP_ALIVE` / `keep_alive`（默认 5 分钟，可设 `-1` 常驻）；`OLLAMA_MAX_QUEUE` 默认 512 [Ollama FAQ](https://docs.ollama.com/faq)。
- **量化/多模型**：默认 GGUF，支持 Q2_K–Q8_0 全档位；显存足够时多模型可同时常驻 [量化指南](https://eastondev.com/blog/en/posts/ai/20260422-ollama-gguf-quantization/)。

## 2. vLLM

- **OpenAI 兼容服务 + tool-call parser**：内置 `--tool-call-parser` 多解析器：`hermes`（Hermes/Qwen）、`llama3_json`（Llama 3.x）、`mistral`、`granite`、`jamba`、`internlm` 等，需配套对应 chat template [vLLM tool_calling](https://docs.vllm.ai/en/stable/features/tool_calling/)。
- **结构化输出 / guided decoding**：支持 `xgrammar`、`outlines`、`lm-format-enforcer` 后端，默认 `auto` 选优；`xgrammar` 在 grammar 复用时缓存效果最佳。约束解码可 **100% 保证合法 JSON**，代价为约 2–15% 生成耗时 [vLLM structured outputs](https://docs.vllm.ai/en/v0.8.4/features/structured_outputs.html)。
- **吞吐换显存**：PagedAttention + 连续批处理（continuous batching）使同卡吞吐较朴素 PyTorch 提升 3–5×，较 HF Transformers 多用户场景可达 ~24×；`--gpu-memory-utilization` 0.90→0.95 调 KV 池，支持 tensor/pipeline 并行 2–8+ 卡 [Spheron 优化指南](https://www.spheron.network/blog/llm-serving-optimization-continuous-batching-paged-attention/)。
- **适用规模**：需 CUDA GPU（A100/H100/4090 级），适合数据中心 / 产线服务器的高并发多用户服务，非边缘纯 CPU 场景。

## 3. llama.cpp / LM Studio（对比项）

- **llama.cpp**：原生 GBNF（GGML-BNF）语法约束，可将 JSON Schema 子集转 GBNF 强约束输出；`llama-server` 提供 `/v1/chat/completions`，tool 通过注入 prompt + grammar 实现。复杂 tool schema（多可选参数）下 GBNF 偶发编译失败 / 500 [llama.cpp README](https://github.com/ggml-org/llama.cpp/blob/master/README.md)、[grammars 文档](https://github.com/ggml-org/llama.cpp/blob/master/grammars/README.md)。
- **LM Studio**：`/v1/chat/completions` 与 `/v1/responses` 完整对齐 OpenAI Function Calling 格式，2025 起新增自定义工具与远程 MCP 支持；含 GUI/`lms` CLI，底层同样 GGUF/llama.cpp [LM Studio Tool Use](https://lmstudio.ai/docs/developer/openai-compat/tools)。

## 4. 横向对比

| 维度 | Ollama | vLLM | llama.cpp |
|---|---|---|---|
| 部署简易度 | 极高（单二进制/容器，零调参） | 中（需 CUDA、调显存/并行） | 中（需编译/配模型与模板） |
| tool-use 可靠性 | 高（走原生 `/api/chat`；兼容层流式有坑） | 高（多 parser + 约束解码保证合法） | 中（GBNF 强约束，复杂 schema 偶崩） |
| 吞吐 | 中（适中并发，非高 QPS） | 高（3–5×，连续批处理） | 中低（单/少并发为主） |
| 边缘适配 | 强（CPU/单消费卡，GGUF 量化） | 弱（依赖 GPU） | 强（CPU 友好，可极致量化） |
| 结构化输出约束 | JSON Schema（兼容层） | xgrammar/outlines，100% 合法 | GBNF 原生强约束 |

## 5. 选型判断

**"边缘工控机优先 Ollama、数据中心/产线服务器用 vLLM" — 成立。** 依据：
- 边缘端：Ollama 单二进制部署、GGUF 全量化档位、CPU/单卡可跑、内置 keep-alive 常驻与多模型驻留，运维成本最低 [FAQ](https://docs.ollama.com/faq)；llama.cpp/LM Studio 同样适合边缘但调参或图形化偏重。
- 数据中心：vLLM 的 PagedAttention + 连续批处理在高并发下吞吐显著领先，约束解码保证 tool/JSON 100% 合法，适合产线多 Agent 并发 [Spheron](https://www.spheron.network/blog/llm-serving-optimization-continuous-batching-paged-attention/)。
- 实施提醒：Ollama 接入 Agent 框架时**优先原生 `/api/chat` 而非 OpenAI 兼容层流式**，规避 tool call 丢失 [Issue #12557](https://github.com/ollama/ollama/issues/12557)。

> 备注：各引擎具体版本号能力随版本演进，本文以 2025–2026 官方文档与社区为准；精确到 patch 级的能力差异未找到可逐版本对照的可靠公开数据。
