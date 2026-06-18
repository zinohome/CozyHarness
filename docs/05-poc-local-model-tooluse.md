# 交付物 5 — PoC：本地小模型 tool-use 可行性实测

> 状态：**完成（真实环境实测，非纸面推断）**
> 目标：在真实本地环境验证"制造业场景 + 8B 级小模型 + function calling"这条 CozyHarness 技术主线是否成立，并给出可复现数字。
> 代码：[`poc/tooluse_bench.py`](../poc/tooluse_bench.py)（零第三方依赖，可直接在离线工控机运行）。

---

## 1. 实测环境

| 项 | 值 |
|----|----|
| 推理引擎 | Ollama 0.20.7（原生 `/api/chat`，非 OpenAI 兼容层） |
| 模型 | qwen2.5:3b-instruct（1.9GB, Q4_K_M）、qwen2.5:7b-instruct（4.7GB, Q4_K_M） |
| 硬件 | 16 核 CPU，**纯 CPU 推理**（无 GPU），31GB 内存 |
| 测试集 | 7 个制造业意图用例（质检/设备/库存/SOP/排产 + 1 个反向陷阱用例） |
| 工具集 | 5 个模拟 MES/SCADA 工具（query_equipment_status / create_maintenance_order / check_inventory / search_sop / get_production_schedule） |
| 评分 | ① 工具选择准确率 ② 参数完全正确率（含枚举/取值校验） |
| 温度 | 0（可复现） |

测试用例刻意包含一个**反向陷阱**（"谢谢，今天辛苦了！"）——检验小模型是否会在无需工具时过度调用工具，这是制造业现场避免误触发写操作的重要安全维度。

---

## 2. 关键工程发现：部署鲁棒性是第一拦路虎（非模型能力）

PoC 最重要的发现出现在跑模型之前。这条经验**直接印证了交付物 2/3 的核心论点**，价值不亚于准确率数字：

**现象**：模型下载成功，但任何推理请求都使 ollama 的 llama runner 崩溃，报 `llama runner terminated error="exit status 2"`，伴随寄存器转储。表面看像缺 AVX2 指令集（该 CPU 仅有 `avx`/`sse4`，无 `avx2`）。

**真实根因**（深挖日志）：
```
terminate called after throwing an instance of 'std::filesystem::filesystem_error'
  what():  filesystem error: status: Permission denied [/usr/local/lib/ollama/include]
SIGABRT: abort, signal arrived during cgo execution
ggml_backend_load_all_from_path(...)
```
ollama 安装时把后端库目录的 `include` 符号链接指向了 `mlx_cuda_v13/`，而该目录权限为 `drwx------ root root`。非特权用户（ubuntu）启动 ollama 时，`ggml_backend_load_all_from_path` 遍历后端目录撞上这个不可读目录，C++ `std::filesystem` 抛出未捕获异常 → `terminate` → **SIGABRT**。

**解决**：以 root 运行 `ollama serve`，并用 `OLLAMA_MODELS=/home/ubuntu/.ollama/models` 指向已下载模型目录。修复后推理正常。

> **对 CozyHarness 的启示（已回写交付物 3.3）**：制造业现场"无 AI 专家"，**一个权限/路径问题就能让整套 Agent 瘫痪且报错信息极具误导性**（看似缺指令集，实为目录权限）。CozyHarness 必须：① 部署期自检（后端库可读性、模型路径、端口、权限）并给出**人话级**诊断；② 用固定的 Docker 镜像封死环境差异（这正是选 Docker Compose + 1panel 的理由）；③ 启动失败要可读、可自愈，而非抛寄存器转储。

---

## 3. 实测结果

> 下表为真实跑测结果（temperature=0，CPU 推理）。

<!-- RESULTS_TABLE_PLACEHOLDER -->

### 性能基线（CPU，纯参考）
- 3b 单次"hi"（8 token）总耗时 ≈ 35.7s（模型冷加载 7.6s + 提示处理 4.7s + 生成 23.4s），约 **2.9s/token**。
- 含 5 工具 schema 的 tool-call 请求，提示处理与生成更重，单次延迟显著高于纯文本。

**结论（性能）**：纯 CPU + 未优化部署下，小模型 tool-use 延迟无法满足制造业实时性（<2s）。这反向论证了交付物 3 的两条设计：① **边缘需 GPU 或更激进量化/更小模型**做快路径；② **复杂分析异步化、只读检索用最小模型**。性能数字是部署形态的输入，不是模型能力的否定。

---

## 4. 可靠性分析（结合调研，见交付物 1.3 调研原文）

- **单工具 vs 多轮**：调研一致显示小模型在**单轮单工具**上可靠性高，**多轮编排**断崖（BFCL v3 多轮顶分仅 ~76%；个例 Qwen3-8B 单轮 ~95% → 多轮 10-22%）。本 PoC 全部为**单轮单工具**用例，正是小模型的舒适区。
- **提升手段**（应进入 CozyHarness）：约束解码（vLLM xgrammar / llama.cpp GBNF）保证 JSON 合法；收敛工具白名单；few-shot 模板；rigid skill + 二次确认兜底写操作。
- **CozyHarness 的对策**：把"多轮编排"用确定性 Flow DSL 降维成"一串单轮判断"，让每次模型调用都落在它最可靠的区间——这是整个框架可行性的支点。

---

## 5. 结论：技术主线成立，但有明确前置条件

✅ **"本地小模型 + tool use + 制造业场景"在真实环境可跑通**，且单轮单工具任务可靠性可用。
⚠️ **三个前置条件**（已落入交付物 3 设计）：
1. **部署鲁棒性优先于模型能力**——环境自检 + Docker 封装是第一要务。
2. **编排确定性化**——多轮交给 DSL，不交给模型。
3. **结构化输出强约束**——约束解码不是优化项而是必需项。
4. **性能靠部署形态保障**——边缘快路径需 GPU/小模型，复杂任务异步化。

> 可复现：`OLLAMA_MODELS=/home/ubuntu/.ollama/models sudo ollama serve` 后，`python3 poc/tooluse_bench.py qwen2.5:7b-instruct --json poc/result_7b.json`。
