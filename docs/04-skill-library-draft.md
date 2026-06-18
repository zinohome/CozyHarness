# 交付物 4 — CozyHarness 制造业 Skill 库草案（24 个）

> 状态：**完成（完整目录，24 个 ≥ 要求的 20+）**。每个 skill 给出可直接落地的 frontmatter（`name` + `Use when…` 描述）、类型（rigid/flexible）、依赖的 Tool、以及对小模型的适配要点。
> 格式说明：完全兼容交付物 1.2 分析的 Harness/skills.sh frontmatter 规范——`description` 写"使用时机"而非"是什么"，正文承载流程/决策树/checklist/红旗清单。可被 CozyHarness 的两段式加载器（目录常驻、正文懒加载）直接挂载。

## 设计原则（小模型适配）

1. **description 是触发的唯一依据** → 写法统一为"Use when …"，关键词密集，提升弱模型的 skill 选中率。
2. **rigid skill 配红旗清单** → 制造业合规/安全类一律 rigid，逐字遵循。
3. **每个 skill 显式声明可用 Tool 白名单** → 收敛小模型的工具选择空间（工具越少，选对率越高，见交付物 5）。
4. **写控制类操作走"二次确认/审批"子流程** → 副作用分级（交付物 1.3）落到 skill 层。

---

## A. 质量管理（5）

### A1. `quality-inspection-report`
```yaml
name: quality-inspection-report
description: Use when a vision/AOI inspection batch finishes and an operator
  or MES asks to summarize defects, generate a QC report, or explain why a
  batch failed. Triggers - "生成质检报告", "这批为什么不合格", "缺陷汇总".
type: rigid
tools: [query_inspection_result, search_sop, create_quality_record]
```
要点：先取检测原始结果 → 按缺陷码聚合（卸载到代码沙箱，不把上千条明细读进上下文）→ 对照 SOP 判定 → 生成结构化报告。红旗："数据不全就下结论"=停。

### A2. `defect-root-cause-analysis`
```yaml
name: defect-root-cause-analysis
description: Use when a recurring defect pattern appears and someone asks for
  root-cause analysis, 5-Why, or fishbone reasoning over process/material/
  machine data. Triggers - "根因分析", "为什么一直出现这个缺陷", "5Why".
type: flexible
tools: [query_inspection_result, query_equipment_status, check_material_batch]
```

### A3. `spc-anomaly-watch`
```yaml
name: spc-anomaly-watch
description: Use when monitoring SPC control charts and a point breaches control
  limits or shows a run/trend, and the system must classify the rule violation
  (Western Electric) and recommend action. Triggers - "SPC 报警", "超出控制限".
type: rigid
tools: [query_spc_series, create_quality_record]
```

### A4. `incoming-material-judge`
```yaml
name: incoming-material-judge
description: Use when an incoming material/IQC inspection needs an accept /
  reject / concession decision against spec and supplier history.
  Triggers - "来料判定", "IQC", "这批料能不能用".
type: rigid
tools: [check_material_batch, search_sop, create_quality_record]
```

### A5. `coa-compliance-check`
```yaml
name: coa-compliance-check
description: Use when a Certificate of Analysis or test report must be checked
  against required spec ranges and regulatory limits for compliance.
  Triggers - "COA 审查", "检测报告合规", "指标是否达标".
type: rigid
tools: [search_sop, query_inspection_result]
```

## B. 设备与维护（5）

### B1. `equipment-health-diagnose`
```yaml
name: equipment-health-diagnose
description: Use when sensor data (vibration/temperature/current) on a machine
  looks abnormal and someone asks for a health assessment or fault hypothesis.
  Triggers - "设备健康", "振动异常", "这台机床是不是要坏了".
type: flexible
tools: [query_equipment_status, query_timeseries, search_sop]
```

### B2. `maintenance-order-create`
```yaml
name: maintenance-order-create
description: Use when a fault is confirmed and a maintenance work order must be
  created in MES with correct equipment, fault description and priority.
  Triggers - "开维护工单", "报修", "创建保养任务".
type: rigid
tools: [create_maintenance_order, query_equipment_status]
```
要点：**写操作**，正文内置二次确认子流程（回显工单内容 → 等确认 → 提交）。红旗："优先级凭感觉填"=停，必须依据故障等级矩阵。

### B3. `predictive-maintenance-advisor`
```yaml
name: predictive-maintenance-advisor
description: Use when historical degradation trends suggest scheduling
  preventive maintenance before failure, and a recommendation/window is asked.
  Triggers - "预测性维护", "什么时候该保养", "剩余寿命".
type: flexible
tools: [query_timeseries, get_production_schedule, create_maintenance_order]
```

### B4. `spare-parts-readiness`
```yaml
name: spare-parts-readiness
description: Use when planning a maintenance task and the required spare parts'
  stock and lead time must be verified before scheduling downtime.
  Triggers - "备件够不够", "维修要的件有没有货".
type: flexible
tools: [check_inventory, create_maintenance_order]
```

### B5. `downtime-triage`
```yaml
name: downtime-triage
description: Use when a line stops unexpectedly and the operator needs fast
  triage - likely cause, immediate checks, and whether to escalate.
  Triggers - "停机了怎么办", "产线停了", "紧急排查".
type: rigid
tools: [query_equipment_status, search_sop, create_maintenance_order]
```

## C. 生产与计划（4）

### C1. `production-schedule-query`
```yaml
name: production-schedule-query
description: Use when someone asks what is scheduled on a line/date, sequence
  of orders, or current WIP progress against plan.
  Triggers - "排产", "今天产线排了什么", "工单进度".
type: flexible
tools: [get_production_schedule, query_work_order]
```

### C2. `bottleneck-identify`
```yaml
name: bottleneck-identify
description: Use when throughput is below target and the constraining station/
  process (bottleneck) must be identified from cycle-time and queue data.
  Triggers - "瓶颈在哪", "产能上不去", "卡在哪道工序".
type: flexible
tools: [query_timeseries, get_production_schedule]
```

### C3. `changeover-checklist`
```yaml
name: changeover-checklist
description: Use when a product changeover/SMED is about to happen and the
  operator needs the validated step-by-step changeover and verification list.
  Triggers - "换型", "换产准备", "SMED 步骤".
type: rigid
tools: [search_sop, query_work_order]
```

### C4. `oee-explain`
```yaml
name: oee-explain
description: Use when OEE/availability/performance/quality numbers need to be
  computed or explained, with the loss breakdown for a line and shift.
  Triggers - "OEE 多少", "稼动率", "效率损失在哪".
type: flexible
tools: [query_timeseries, query_work_order]
```

## D. 供应链与库存（3）

### D1. `inventory-alert`
```yaml
name: inventory-alert
description: Use when stock for a material must be checked against safety stock
  and a replenishment alert/suggestion is requested.
  Triggers - "库存预警", "快不够了吗", "要不要补货".
type: flexible
tools: [check_inventory, query_work_order]
```

### D2. `demand-forecast-brief`
```yaml
name: demand-forecast-brief
description: Use when near-term material demand must be estimated from the
  production schedule and BOM to drive purchasing.
  Triggers - "需求预测", "下周要备多少料", "采购建议".
type: flexible
tools: [get_production_schedule, query_bom, check_inventory]
```

### D3. `supplier-delivery-track`
```yaml
name: supplier-delivery-track
description: Use when an inbound purchase order's delivery status/ETA must be
  checked and at-risk shortages flagged against production need.
  Triggers - "到货了吗", "供应商交期", "缺料风险".
type: flexible
tools: [query_purchase_order, check_inventory, get_production_schedule]
```

## E. 工艺与知识（4）

### E1. `sop-retrieve`
```yaml
name: sop-retrieve
description: Use when an operator or engineer asks how to perform a process
  step, parameter setting, or standard procedure for a given operation.
  Triggers - "怎么操作", "SOP", "工艺参数是多少", "标准做法".
type: flexible
tools: [search_sop]
```
要点：纯检索（RAG over pgvector），无写副作用，可由最小的模型承担——典型单工具高频场景。

### E2. `sop-version-audit`
```yaml
name: sop-version-audit
description: Use when verifying which SOP version is current/effective for a
  process and whether a referenced document is obsolete or superseded.
  Triggers - "SOP 版本", "这份文件还有效吗", "最新版工艺".
type: rigid
tools: [search_sop, query_document_meta]
```

### E3. `operator-assist`
```yaml
name: operator-assist
description: Use when a frontline operator describes a symptom or asks for
  step-by-step guidance handling an on-machine situation in plain language.
  Triggers - "机器报这个错怎么办", "操作指导", "现场提示".
type: flexible
tools: [search_sop, query_equipment_status, query_fault_kb]
```

### E4. `process-param-recommend`
```yaml
name: process-param-recommend
description: Use when recommending process parameters (speed/feed/temp) for a
  new material or part by retrieving validated historical settings.
  Triggers - "参数推荐", "这个料用什么参数", "工艺设定".
type: flexible
tools: [search_sop, query_timeseries]
```

## F. 安全·合规·平台基础（3）

### F1. `safety-permit-guard` (rigid, 安全护栏)
```yaml
name: safety-permit-guard
description: Use BEFORE any action that writes to or controls equipment, to
  verify safety interlocks, permits-to-work and authorization are satisfied.
  ALWAYS runs ahead of write-control skills. Triggers - any device write,
  "下发指令", "启动设备", "改参数".
type: rigid
tools: [check_permit, query_equipment_status]
```
要点：这是 CozyHarness 的"红旗护栏"母 skill——所有写控制类 skill 必须先过它（对应交付物 1.3 的副作用分级 + 1.2.3 的反合理化护栏）。

### F2. `compliance-audit-trail`
```yaml
name: compliance-audit-trail
description: Use when an action must be recorded for traceability/audit
  (who/what/when/why) to satisfy regulatory or quality-system requirements.
  Triggers - "留痕", "审计记录", "可追溯".
type: rigid
tools: [create_quality_record, query_document_meta]
```

### F3. `offline-degrade-router`
```yaml
name: offline-degrade-router
description: Use when network to a backend system (MES/ERP) is unavailable and
  the task must degrade gracefully - queue writes, serve cached reads, or defer.
  Triggers - 自动判定 - tool 返回连接失败 / "系统连不上".
type: rigid
tools: [check_connectivity, enqueue_offline_op]
```
要点：制造业离线刚需（交付物 3.3 降级策略的 skill 化）——读走缓存、写入本地队列待补偿。

---

## 汇总

| 域 | 数量 | rigid | flexible |
|----|------|-------|----------|
| A 质量 | 5 | 4 | 1 |
| B 设备维护 | 5 | 2 | 3 |
| C 生产计划 | 4 | 1 | 3 |
| D 供应链 | 3 | 0 | 3 |
| E 工艺知识 | 4 | 1 | 3 |
| F 安全平台 | 3 | 3 | 0 |
| **合计** | **24** | **11** | **13** |

**观察**：安全/合规/写控制类全部 rigid（11 个），数据查询/分析类多为 flexible。这与交付物 5 实测一致——小模型在**只读单工具**任务上可靠性最高，应优先把这类做成 flexible 让小模型独立承担；**写控制/多轮**任务用 rigid skill + 强约束 + 二次确认兜底。

下一步（待续）：为 10 个高频 skill 编写完整正文（决策树 + 红旗清单 + few-shot 模板），并按交付物 5 的方法对每个 skill 做小模型选中率回归测试。
