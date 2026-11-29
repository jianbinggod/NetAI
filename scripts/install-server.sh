#!/usr/bin/env bash
# NetAI 服务端一键安装脚本
#
# 用法:
#   bash scripts/install-server.sh [端口] [安装目录]
#   bash scripts/install-server.sh 8009 /opt/netai
#
# 脚本会完成：
#   1. 检查 Python / nginx
#   2. 创建虚拟环境并安装依赖
#   3. 生成配置文件
#   4. 注册 systemd 服务（开机自启）
#   5. 配置 nginx 站点
#   6. 放行防火墙端口
set -euo pipefail

PORT="${1:-8009}"
APP_DIR="${2:-/opt/netai}"
SERVICE="netai-backend"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

log()  { printf '\033[36m[NetAI]\033[0m %s\n' "$*"; }
warn() { printf '\033[33m[NetAI]\033[0m %s\n' "$*"; }
die()  { printf '\033[31m[NetAI]\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "请用 root 运行：sudo bash scripts/install-server.sh"

# ---------- 1. 环境检查 ----------
log "检查运行环境"

PYBIN=""
for c in python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1; then
    PYBIN="$(command -v "$c")"
    break
  fi
done
[ -n "$PYBIN" ] || die "未找到 python3（需要 3.10 及以上）"

PYVER="$("$PYBIN" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
log "Python: $PYBIN ( $PYVER )"

if command -v nginx >/dev/null 2>&1; then
  HAS_NGINX=1
  log "nginx: 已安装"
else
  HAS_NGINX=0
  warn "nginx: 未安装，将跳过站点配置"
  warn "      CentOS: yum install -y nginx"
  warn "      Ubuntu: apt install -y nginx"
fi

# ---------- 2. 复制文件 ----------
log "安装到 $APP_DIR"
mkdir -p "$APP_DIR"
rm -rf "$APP_DIR/backend"
cp -r "$REPO_DIR/backend" "$APP_DIR/backend"
mkdir -p "$APP_DIR/backend/data"

if [ -d "$REPO_DIR/frontend/dist" ]; then
  rm -rf "$APP_DIR/frontend-dist"
  cp -r "$REPO_DIR/frontend/dist" "$APP_DIR/frontend-dist"
else
  warn "未找到 frontend/dist，前端需要单独构建后部署"
fi

# ---------- 3. 依赖 ----------
log "创建虚拟环境并安装依赖"
cd "$APP_DIR/backend"
"$PYBIN" -m venv .venv
./.venv/bin/pip install -q --upgrade pip
./.venv/bin/pip install -q -r requirements.txt
log "依赖安装完成"

# ---------- 4. 配置 ----------
if [ ! -f "$APP_DIR/backend/.env" ]; then
  cat > "$APP_DIR/backend/.env" <<'ENVEOF'
LLM_API_KEY=
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-chat
ALLOW_EXECUTE=true
DRY_RUN_DEFAULT=true
INVENTORY_PATH=devices.yaml
ENVEOF
  log "已生成 $APP_DIR/backend/.env（需要填写 LLM_API_KEY）"
fi

# ---------- 5. systemd ----------
log "注册 systemd 服务"
cat > "/etc/systemd/system/$SERVICE.service" <<UNITEOF
[Unit]
Description=NetAI backend (LLM planner API)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$APP_DIR/backend
Environment=PYTHONUNBUFFERED=1
ExecStart=$APP_DIR/backend/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8101
Restart=always
RestartSec=3
StandardOutput=append:/var/log/netai-backend.log
StandardError=append:/var/log/netai-backend.log

[Install]
WantedBy=multi-user.target
UNITEOF

systemctl daemon-reload
systemctl enable "$SERVICE" >/dev/null 2>&1
systemctl restart "$SERVICE"

# ---------- 6. nginx ----------
if [ "$HAS_NGINX" -eq 1 ] && [ -d "$APP_DIR/frontend-dist" ]; then
  log "配置 nginx 站点（端口 $PORT）"
  mkdir -p /var/www/netai
  cp -r "$APP_DIR/frontend-dist/." /var/www/netai/
  if [ -f /var/www/netai/config.js ]; then :; fi

  cat > /etc/nginx/conf.d/netai.conf <<NGXEOF
server {
    listen $PORT;
    server_name _;
    root /var/www/netai;
    index index.html;

    location = /config.js { add_header Cache-Control "no-store"; }

    location /api/ {
        proxy_pass http://127.0.0.1:8101;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_buffering off;
        proxy_read_timeout 300s;
    }

    location / { try_files \$uri \$uri/ /index.html; }
}
NGXEOF

  chmod -R 755 /var/www/netai
  restorecon -R /var/www/netai 2>/dev/null || true
  nginx -t && systemctl reload nginx

  if command -v firewall-cmd >/dev/null 2>&1; then
    firewall-cmd --permanent --add-port="$PORT/tcp" >/dev/null 2>&1 || true
    firewall-cmd --reload >/dev/null 2>&1 || true
  elif command -v ufw >/dev/null 2>&1; then
    ufw allow "$PORT/tcp" >/dev/null 2>&1 || true
  fi
fi

# ---------- 7. 自检 ----------
sleep 2
log "自检"
if curl -s --max-time 5 http://127.0.0.1:8101/api/health >/dev/null 2>&1; then
  log "后端接口正常"
else
  warn "后端接口尚未响应，查看日志：tail -f /var/log/netai-backend.log"
fi

cat <<SUMMARY

\033[32m安装完成\033[0m

  安装目录   $APP_DIR
  配置文件   $APP_DIR/backend/.env
  服务名称   $SERVICE
  后端端口   8101（仅本机）
  日志       /var/log/netai-backend.log

下一步：
  1. 编辑 $APP_DIR/backend/.env 填写 LLM_API_KEY
  2. systemctl restart $SERVICE
  3. 浏览器访问 http://<服务器IP>:$PORT/

常用命令：
  systemctl status $SERVICE
  systemctl restart $SERVICE
  tail -f /var/log/netai-backend.log
SUMMARY
