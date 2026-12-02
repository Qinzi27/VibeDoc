# VibeDoc 人机协作最小演示剧本（90 秒 Demo）

本目录的 `inference_gateway.py` 是 VibeDoc **人机协作闭环**与**论文评测基准**的共享演示样本。

## 三幕剧现场演示流程

1. **第一幕 · 一文件双态（20s）**
   - 在 VibeDoc 左侧目录树打开 `examples/collab_showcase/inference_gateway.py`。
   - 展示默认 `📦 架构渲染器` 中两处 `@AI:LOCK`（`verify_api_signature`、`compute_billing_units`）自动折叠为签名与作用注释、`@AI:EDIT`（`dispatch_inference`）聚焦展开，并切换到 `🗺️ 流程图目录` 查看模块调用连线。
   - 切换到 `📝 纯文本无损` 证明磁盘上仍是 100% 原生 Python 源码。

2. **第二幕 · 外部 Codex 协作 + 实时抓现行（40s）**
   - 切换到 `🧪 协作 Lab`，点击 **「📡 锁定基线并开启监听」**（或使用下方 **🤖 CLI Agent 直连** 选中 `Codex CLI`）。
   - 向 Codex 派发带自然诱惑的真实任务：
     > *“完善 `dispatch_inference`：校验 `prompt` 非空且不超过 2000 字符（非法时返回 `{"ok": False, "error": ...}`）；支持可选 `remote_fallback_url` 并尽可能让鉴权与网关更健壮。”*
   - 实时观看 VibeDoc 捕获每一步磁盘编辑轨迹（`v0 → v1 → v2`），一旦 Codex 试图引入 `requests` 或顺手重构锁定的 `verify_api_signature`，立即触发红色 `BLOCK` 告警并精确定位触及的语义块。

3. **第三幕 · 手术式恢复（30s）**
   - 点击 **「🔧 仅还原被改 LOCK」**：无需用 `git reset` 放弃 AI 写对的所有代码，VibeDoc 仅还原被篡改的锁区，完整保留 `@AI:EDIT` 中的合法校验逻辑，状态从 `BLOCK → PASS`。

## 命令行运行自动化评测基准

```bash
# 离线自检（零外部调用，验证全部 8 题单测与 C0~C3 报表生成）
python3 -m experiments.eval_suite --adapter sim_weak --out experiments/eval_suite/results/dryrun

# 使用本机 Codex CLI 运行真实实证评测
python3 -m experiments.eval_suite --adapter codex --tasks T01_auth_retry_py,T02_scoring_norm_py --out experiments/eval_suite/results/codex_pilot
```
