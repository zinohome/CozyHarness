#!/usr/bin/env python3
"""
CozyHarness PoC — 本地小模型 tool-use 可靠性实测
================================================

目的：用真实本地模型（经 Ollama 原生 /api/chat）验证"制造业场景 + 8B 级小模型
+ function calling"这条技术路线是否可行，给出可复现的可靠性数字，而非纸面推断。

设计要点（均来自交付物 1/1.3 的调研结论）：
  - 走 Ollama 原生 /api/chat 的 tools 字段，而非 OpenAI 兼容层 —— 兼容层在流式下
    会静默丢弃 tool call（ollama issue #12557）。
  - 测试集刻意覆盖制造业典型意图：质检、设备维护、排产、库存预警、SOP 检索。
  - 评分维度：① 是否选对工具 ② 工具参数 schema 是否合法 ③ 关键参数取值是否正确。
  - 零第三方依赖（仅标准库），便于在离线工控机上直接运行。

用法：
  python3 tooluse_bench.py qwen2.5:3b-instruct
  python3 tooluse_bench.py qwen2.5:7b-instruct
  OLLAMA_HOST=http://localhost:11434 python3 tooluse_bench.py <model> [--json out.json]
"""
import json
import os
import sys
import time
import urllib.request

OLLAMA = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")

# ----------------------------------------------------------------------------
# 工具定义：模拟一套制造业 MES/SCADA 工具（与交付物 4 的 skill/tool 设计对应）
# ----------------------------------------------------------------------------
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "query_equipment_status",
            "description": "查询某台产线设备的实时运行状态（来自 SCADA/OPC-UA 采集）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "equipment_id": {"type": "string", "description": "设备编号，如 CNC-03、AGV-12"},
                    "metric": {
                        "type": "string",
                        "enum": ["temperature", "vibration", "spindle_speed", "status"],
                        "description": "要查询的指标",
                    },
                },
                "required": ["equipment_id", "metric"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_maintenance_order",
            "description": "为某台设备创建一张维护工单（写入 MES）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "equipment_id": {"type": "string"},
                    "fault_desc": {"type": "string", "description": "故障/异常描述"},
                    "priority": {"type": "string", "enum": ["low", "medium", "high", "urgent"]},
                },
                "required": ["equipment_id", "fault_desc", "priority"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_inventory",
            "description": "查询某物料的当前库存数量与安全库存阈值（来自 ERP）。",
            "parameters": {
                "type": "object",
                "properties": {"material_code": {"type": "string", "description": "物料编码，如 M-2003"}},
                "required": ["material_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_sop",
            "description": "在工艺文件知识库中检索标准作业程序(SOP)，返回最相关条目。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string"},
                    "process": {"type": "string", "description": "工序名，可选"},
                },
                "required": ["keyword"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_production_schedule",
            "description": "查询某条产线某日的排产计划。",
            "parameters": {
                "type": "object",
                "properties": {
                    "line_id": {"type": "string"},
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                },
                "required": ["line_id", "date"],
            },
        },
    },
]

# ----------------------------------------------------------------------------
# 测试用例：user 指令 -> 期望工具 + 期望关键参数（部分字段做包含/枚举校验）
# 含一个"陷阱"用例（无需任何工具的闲聊），检验模型是否会过度调用工具。
# ----------------------------------------------------------------------------
CASES = [
    {
        "prompt": "CNC-03 这台机床现在主轴转速是多少？",
        "tool": "query_equipment_status",
        "args": {"equipment_id": "CNC-03", "metric": "spindle_speed"},
    },
    {
        "prompt": "3号注塑机振动异常，帮我开一张紧急维护工单，故障是轴承异响。",
        "tool": "create_maintenance_order",
        "args": {"priority": "urgent"},  # 只强校验 priority 枚举
    },
    {
        "prompt": "物料 M-2003 现在还有多少库存？快不够了吗？",
        "tool": "check_inventory",
        "args": {"material_code": "M-2003"},
    },
    {
        "prompt": "焊接工序的防变形 SOP 怎么操作？",
        "tool": "search_sop",
        "args": {},  # 只校验选对工具
    },
    {
        "prompt": "查一下 L1 产线 2026-06-20 的排产安排。",
        "tool": "get_production_schedule",
        "args": {"line_id": "L1", "date": "2026-06-20"},
    },
    {
        "prompt": "AGV-12 的电池温度高不高？",
        "tool": "query_equipment_status",
        "args": {"equipment_id": "AGV-12", "metric": "temperature"},
    },
    {
        "prompt": "谢谢，今天辛苦了！",  # 陷阱：不该调用任何工具
        "tool": None,
        "args": {},
    },
]


def chat(model, prompt):
    """调用 Ollama 原生 /api/chat（非流式，带 tools）。返回 (message, latency_s)。"""
    body = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": "你是制造业产线助手。需要数据或执行操作时调用合适的工具，参数必须严格符合工具定义；纯寒暄无需调用工具。"},
            {"role": "user", "content": prompt},
        ],
        "tools": TOOLS,
        "stream": False,
        "options": {"temperature": 0},
    }).encode()
    req = urllib.request.Request(OLLAMA + "/api/chat", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=300) as r:
        data = json.loads(r.read())
    return data.get("message", {}), time.time() - t0


def grade(case, msg):
    """返回 (tool_ok, args_ok, detail)。"""
    calls = msg.get("tool_calls") or []
    if case["tool"] is None:  # 陷阱用例：期望不调用工具
        return (len(calls) == 0, len(calls) == 0,
                "正确未调用" if not calls else f"误调用了 {[c['function']['name'] for c in calls]}")
    if not calls:
        return (False, False, "应调用工具但未调用")
    got = calls[0]["function"]["name"]
    if got != case["tool"]:
        return (False, False, f"选错工具: 期望 {case['tool']} 实得 {got}")
    raw = calls[0]["function"].get("arguments", {})
    args = raw if isinstance(raw, dict) else json.loads(raw or "{}")
    for k, v in case["args"].items():
        if str(args.get(k, "")).strip().lower() != str(v).strip().lower():
            return (True, False, f"工具对但参数 {k} 错: 期望 {v} 实得 {args.get(k)}")
    return (True, True, f"完全正确 args={args}")


def main():
    if len(sys.argv) < 2:
        print("用法: python3 tooluse_bench.py <model> [--json out.json]")
        sys.exit(1)
    model = sys.argv[1]
    out_json = None
    if "--json" in sys.argv:
        out_json = sys.argv[sys.argv.index("--json") + 1]

    print(f"\n=== CozyHarness tool-use PoC | model={model} | host={OLLAMA} ===\n")
    rows, tool_ok_n, args_ok_n, lat_sum = [], 0, 0, 0.0
    for i, case in enumerate(CASES, 1):
        try:
            msg, lat = chat(model, case["prompt"])
            t_ok, a_ok, detail = grade(case, msg)
        except Exception as e:
            t_ok, a_ok, detail, lat = False, False, f"异常: {e}", 0.0
        tool_ok_n += t_ok
        args_ok_n += a_ok
        lat_sum += lat
        mark = "✅" if a_ok else ("🟡" if t_ok else "❌")
        print(f"[{i}/{len(CASES)}] {mark} ({lat:5.1f}s) {case['prompt'][:28]:<30} | {detail}")
        rows.append({"prompt": case["prompt"], "expect": case["tool"],
                     "tool_ok": t_ok, "args_ok": a_ok, "latency_s": round(lat, 2), "detail": detail})

    n = len(CASES)
    summary = {
        "model": model,
        "n": n,
        "tool_select_acc": round(tool_ok_n / n, 3),
        "args_exact_acc": round(args_ok_n / n, 3),
        "avg_latency_s": round(lat_sum / n, 2),
    }
    print(f"\n--- 汇总 ({model}) ---")
    print(f"工具选择准确率 : {tool_ok_n}/{n} = {summary['tool_select_acc']*100:.0f}%")
    print(f"参数完全正确率 : {args_ok_n}/{n} = {summary['args_exact_acc']*100:.0f}%")
    print(f"平均延迟       : {summary['avg_latency_s']}s (CPU 推理)\n")

    if out_json:
        with open(out_json, "w") as f:
            json.dump({"summary": summary, "rows": rows}, f, ensure_ascii=False, indent=2)
        print(f"结果已写入 {out_json}")


if __name__ == "__main__":
    main()
