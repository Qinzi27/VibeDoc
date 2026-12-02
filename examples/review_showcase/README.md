# VibeDoc 变更审查示例与合成验收夹具 (Change Review & Synthetic QC Fixtures)

> **边界声明**：本目录下的 `qc_metrics_synthetic.csv` 与 `qc_config.json` 均为**合成验收数据 (Synthetic Fixture)**，仅用于验证 VibeDoc 的 JSON 参数审查、确定性筛选集合代数与证据绑定行为，**不构成任何真实测序数据或科研阈值建议**。

## 包含文件

1. **`billing_service.py`**（Python 源码审查示例）：
   - 保留完整五类 `@AI:*` 标签（`CONTEXT` / `CONSTRAINT` / `LOCK` / `EDIT` / `SKIP`）及一个未标记函数 `format_invoice_line`。
   - 可用于验证：正常范围应用（A01）、保护对象与越界阻断（A02）、删除/改写 LOCK 标签自改防御（A03）、部分接受修改组（A05）、基线冲突（A06）。
2. **`qc_config.json`**（JSON 参数基线配置）：
   - 对应开发计划书第 9.3 节基线：`min_features=200`, `max_mito_pct=15`, `mito_unit="percent"`, `missing_policy="error"`。
   - 候选 1：仅将 `max_mito_pct` 改为 `10`（基线保留 4 -> 候选保留 2，新增排除 `DEMO/S1/c3` 与 `DEMO/S2/c2`）。
   - 候选 2：将 `min_features` 改为 `0`、`max_mito_pct` 改为 `12`（前后均保留 4 且各样本均保留 2，但对象集合变化：新增保留 `DEMO/S1/c1`，新增排除 `DEMO/S1/c3`）。
3. **`qc_metrics_synthetic.csv`**（只读合成指标表，6 条记录）：
   - 对应开发计划书第 9.4 节固定验收表；预览与应用配置绝不改写此文件。
4. **`analysis_script.R`**（非 Python 源码示例）：
   - 用于验证跨语言诚实检查边界（A10）：可查看行级差异，语法检查明确显示 `不支持 (UNSUPPORTED)`。
