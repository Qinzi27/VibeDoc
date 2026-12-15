# VibeDoc 变更审查示例 · Change review examples

> **边界声明**：本目录下的 `qc_metrics_synthetic.csv` 与 `qc_config.json` 均为**合成验收数据 (Synthetic Fixture)**，仅用于验证 VibeDoc 的 JSON 参数审查、确定性筛选集合代数与证据绑定行为，**不构成任何真实测序数据或科研阈值建议**。

## 公开单细胞数据 · Public PBMC3K

在 2,700 个细胞中比较两套 QC 阈值，按 barcode 导出新增保留和新增排除清单。随附的 R 脚本可从原始矩阵重建指标与参考结果。The application compares the preset against these reference calls offline. [PBMC3K 案例与数据署名](pbmc3k/README.md)

## 函数调用图 · Call graph

在「Python 合规源码提案」中选中 `calculate_discount`，查看 `receipt_line → invoice_total → calculate_discount` 这条间接调用路径。点击函数可跳到定义，用「返回调用图」回到原处。点击「分析跨文件调用」后，选择图中的 `order_summary` 可预览 `checkout/summary.py`。请从包含 `examples` 的项目根目录打开示例，让相对导入能解析到同一个包。分析发生在本机，应用变更前可随时退出。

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
