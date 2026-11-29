#!/usr/bin/env bash
# NetAI 开发环境一键安装
#
# 用法:
#   bash scripts/dev-setup.sh           # 安装依赖
#   bash scripts/dev-setup.sh --run     # 安装并启动前后端
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN=0
[ "${1:-}" = "--run" ] && RUN=1

log() { printf '\033[36m[dev]\033[0m %s\n' "$*"; }

cd "$REPO"

# ---------- 后端 ----------
log "准备后端虚拟环境"
cd "$REPO/backend"
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
./.venv/bin/pip install -q --upgrade pip
./.venv/bin/pip install -q -r requirements.txt

if [ ! -f .env ]; then
  cp .env.example .env
  log "已生成 backend/.env，请填写 LLM_API_KEY"
fi

# ---------- 前端 ----------
log "安装前端依赖"
cd "$REPO/frontend"
if [ -f package-lock.json ]; then
  npm ci
else
  npm install
fi

# ---------- 桌面端（可选） ----------
log "安装桌面端依赖（Linux 下仅用于语法检查）"
python3 -c "import ast,sys; ast.parse(open('$REPO/desktop/desktop.py',encoding='utf-8').read()); print('desktop.py 语法正常')"

# ---------- 运行 ----------
if [ "$RUN" -eq 1 ]; then
  log "启动后端 :8101"
  cd "$REPO/backend"
  ./.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8101 &
  BACKEND_PID=$!

  log "启动前端 :5173"
  cd "$REPO/frontend"
  npm run dev -- --host 0.0.0.0 &
  FRONTEND_PID=$!

  trap 'kill $BACKEND_PID $FRONTEND_PID 2>/dev/null' EXIT INT TERM
  log "后端 http://127.0.0.1:8101  前端 http://127.0.0.1:5173"
  wait
else
  log "依赖安装完成"
  log "启动开发环境: bash scripts/dev-setup.sh --run"
fi
