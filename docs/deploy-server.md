# 服务端部署（Linux）

> 推荐直接使用一键脚本，见 [安装指南](install.md)。
> 本文说明脚本背后的细节，便于自定义部署。

## 前置条件

- Linux（CentOS / Rocky / Ubuntu / Debian）
- Python 3.10+
- nginx（可选）
- 服务器能访问模型接口

## 使用一键脚本

```bash
sudo bash scripts/install-server.sh 8009 /opt/netai
vi /opt/netai/backend/.env       # 填 LLM_API_KEY
systemctl restart netai-backend
```

## 脚本做了什么

### 1. 代码位置

```text
/opt/netai/backend/         服务端代码与虚拟环境
/opt/netai/frontend-dist/   前端构建产物
/var/www/netai/             nginx 静态根目录
```

### 2. 虚拟环境

```bash
cd /opt/netai/backend
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
```

### 3. systemd 服务

`/etc/systemd/system/netai-backend.service`：

```ini
[Unit]
Description=NetAI backend (LLM planner API)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=/opt/netai/backend
Environment=PYTHONUNBUFFERED=1
ExecStart=/opt/netai/backend/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8101
Restart=always
RestartSec=3
StandardOutput=append:/var/log/netai-backend.log
StandardError=append:/var/log/netai-backend.log

[Install]
WantedBy=multi-user.target
```

### 4. nginx 站点

`/etc/nginx/conf.d/netai.conf`：

```nginx
server {
    listen 8009;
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

    location / { try_files $uri $uri/ /index.html; }
}
```

要点：

- `/api/` 反向代理到本机 8101
- 关闭缓冲（`proxy_buffering off`），长任务能实时返回
- 读超时 300 秒，避免模型响应慢被截断
- `config.js` 不缓存，改了立即生效

### 5. 防火墙

```bash
# firewalld
firewall-cmd --permanent --add-port=8009/tcp && firewall-cmd --reload

# ufw
ufw allow 8009/tcp
```

## 手动部署

```bash
cd backend
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
cp .env.example .env

# 前台运行（调试用）
./.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8101

# 或用 systemd 托管
```

前端：把 `frontend/dist` 内容放到任意静态服务器目录，`/api` 反代到 8101。

## 验证

```bash
systemctl status netai-backend
curl http://127.0.0.1:8101/api/health
curl -o /dev/null -w "%{http_code}" http://127.0.0.1:8009/
```

## 日志

```bash
tail -f /var/log/netai-backend.log
```

| 前缀 | 含义 |
|---|---|
| `[chat]` | 一次模型调用 |
| `[chat-error]` | 模型调用异常 |
| `[chat-retry]` | 模型调用重试 |
| `[topology]` | 拓扑采集结果 |

## 更新

```bash
tar czf /root/backup.tar.gz /opt/netai/backend/.env /opt/netai/backend/devices.yaml /opt/netai/backend/data
sudo bash scripts/install-server.sh 8009 /opt/netai
```

脚本不会覆盖配置与数据目录。
