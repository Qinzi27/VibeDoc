#!/usr/bin/env bash
# VibeDoc 自动化构建与音频/渲染流水线脚本 (Shell Pipeline Demo)
# 用途：演示 Shell 脚本的头文件卡片、安全标志、环境变量胶囊、阶段分块与子脚本跳转

set -euo pipefail

export VIBEDOC_ENV="${1:-production}"
export PORT="${VIBEDOC_PORT:-8765}"
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_FILE="/tmp/vibedoc_pipeline.log"

# @AI:CONSTRAINT [必须优先校验 Python 3.9+ 运行时与端口状态，严禁强行杀死非 VibeDoc 进程]

# ==========================================
# Step 1: 环境与依赖预检 (Preflight Check)
# ==========================================
check_runtime() {
  echo "[1/3] 正在检查 Python 运行时与核心解析器..."
  python3 --version
  if [[ ! -f "${ROOT_DIR}/core/parser.py" ]]; then
    echo "错误: 缺失核心解析模块 core/parser.py" >&2
    exit 1
  fi
}

# @AI:LOCK [端口清理与守护进程握手逻辑已稳定，禁止修改]
ensure_clean_port() {
  local target_port="$1"
  if lsof -i ":${target_port}" >/dev/null 2>&1; then
    echo "端口 ${target_port} 已被占用，正在平滑重启 app.py..."
    pkill -f "app.py" || true
    sleep 0.4
  fi
}
# @AI:END

# ==========================================
# Step 2: 静态语法校验与结构快照测试
# ==========================================
# @AI:EDIT [可在此阶段扩展更多前端 JS 或 Python 单元测试脚本]
run_validation_suite() {
  echo "[2/3] 执行前后端架构解析校验..."
  python3 "${ROOT_DIR}/examples/vibe_engine.py" --dry-run || true
  node --check "${ROOT_DIR}/examples/agent_router.js" || true
}
# @AI:END

# ==========================================
# Step 3: 启动 VibeDoc 本地服务并唤醒原生窗口
# ==========================================
launch_vibedoc() {
  check_runtime
  ensure_clean_port "${PORT}"
  echo "[3/3] 启动服务: python3 app.py (PORT=${PORT}, ENV=${VIBEDOC_ENV})"
  nohup python3 "${ROOT_DIR}/app.py" >"${LOG_FILE}" 2>&1 &
}

launch_vibedoc "$@"
