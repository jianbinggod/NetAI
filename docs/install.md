# 安装指南

三种安装方式，按需要选择：

| 方式 | 适用 | 时间 |
|---|---|---|
| [一键安装（服务端）](#服务端一键安装) | Linux 服务器 | 2 分钟 |
| [一键安装（客户端）](#客户端一键安装) | Windows 电脑 | 1 分钟 |
| [从源码安装](#从源码安装) | 开发 / 二次开发 | 10 分钟 |

## 环境要求

### 服务端

| 项目 | 要求 | 说明 |
|---|---|---|
| 系统 | CentOS 7+ / Rocky / Ubuntu 20.04+ / Debian 11+ | 其他发行版需自行调整包管理 |
| Python | 3.10 及以上 | 推荐 3.12 |
| nginx | 任意近期版本 | 可选，用于托管前端 |
| 内存 | 512 MB 起 | 仅调用模型接口，占用很低 |
| 网络 | 能访问模型接口 | 默认 `api.deepseek.com` |
| 权限 | root | 安装 systemd 服务与 nginx 配置 |

### 客户端

| 项目 | 要求 |
|---|---|
| 系统 | Windows 10 / 11（64 位） |
| 浏览器 | Edge 或 Chrome（用于应用窗口） |
| 运行时 | 无需安装 Python，已打包 |
| 网络 | 能访问服务端，且能访问被管理设备 |

### 端口

| 端口 | 用途 | 是否对外 |
|---|---|---|
| 8009 | 网页 + API 入口 | 是，需放行 |
| 8101 | 服务端内部 API | 否，仅本机 |
| 8790 | 客户端界面 | 否，仅本机 |
| 8787 | 客户端设备代理 | 否，仅本机 |

## 服务端一键安装

```bash
# 上传并解压源码包
tar xzf NetAI.tar.gz
cd NetAI

# 一键安装：端口 8009，安装到 /opt/netai
sudo bash scripts/install-server.sh 8009 /opt/netai
```

脚本自动完成：

1. 检查 Python 与 nginx
2. 复制服务端代码到安装目录
3. 创建虚拟环境并安装依赖
4. 生成 `.env` 配置文件
5. 注册 systemd 服务并设置开机自启
6. 配置 nginx 站点、放行防火墙端口
7. 自检后端接口

### 填写模型 Key

```bash
vi /opt/netai/backend/.env
```

```ini
LLM_API_KEY=sk-xxxxxxxx
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-chat
```

```bash
systemctl restart netai-backend
```

### 验证

```bash
systemctl status netai-backend          # active (running)
curl http://127.0.0.1:8101/api/health   # {"ok":true,...}
curl -o /dev/null -w "%{http_code}" http://127.0.0.1:8009/   # 200
```

浏览器打开 `http://<服务器IP>:8009/` 即可看到界面。

### 指定端口与目录

```bash
sudo bash scripts/install-server.sh 8080 /srv/netai
```

### 无 nginx 的服务器

脚本会跳过站点配置。可以用任意静态服务器托管 `frontend/dist`，
并把 `/api` 反向代理到 `http://127.0.0.1:8101`。

### 手动安装（脚本不适用时）

```bash
cd backend
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
cp .env.example .env    # 填写 LLM_API_KEY
./.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8101
```

## 客户端一键安装

1. 解压 `NetAI-Desktop-win64.zip` 到固定目录（例如 `D:\NetAI`）

2. 在程序目录打开 PowerShell，执行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-client.ps1 -Server http://192.168.1.100:8009 -Startup -Launch
```

| 参数 | 作用 |
|---|---|
| `-Server` | 服务端地址，写入 `_internal/web/config.js` |
| `-Startup` | 加入开机启动 |
| `-Launch` | 安装完成后立即启动 |

脚本会：检查服务端可达性 → 写入配置 → 创建桌面快捷方式 → （可选）开机自启 → 启动程序。

3. 首次打开后进入 **设置 → 设备连接方式 → 本地代理**

> Windows 客户端是 PyInstaller 打包产物，部分杀毒软件会误报。
> 如被拦截，请将程序目录加入信任列表。

## 从源码安装

### 一键开发环境

```bash
git clone https://github.com/jianbinggod/NetAI.git
cd NetAI
bash scripts/dev-setup.sh          # 安装依赖
bash scripts/dev-setup.sh --run    # 安装并启动前后端
```

启动后：

- 后端 `http://127.0.0.1:8101`
- 前端 `http://127.0.0.1:5173`（开发服务器，支持热更新）

### 构建生产包

```bash
cd frontend && npm run build       # 产物 frontend/dist
```

Windows 上打包客户端：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-release.ps1
```

产物：`NetAI-Desktop-win64.zip`

## 升级

```bash
# 1. 备份
tar czf /root/netai-backup-$(date +%F).tar.gz \
    /opt/netai/backend/.env \
    /opt/netai/backend/devices.yaml \
    /opt/netai/backend/data

# 2. 更新代码与前端
sudo bash scripts/install-server.sh 8009 /opt/netai

# 3. 服务会自动重启，确认状态
systemctl status netai-backend
```

> 安装脚本不会覆盖 `.env`、`devices.yaml`、`data/`。

## 卸载

```bash
systemctl disable --now netai-backend
rm -f /etc/systemd/system/netai-backend.service
systemctl daemon-reload

rm -f /etc/nginx/conf.d/netai.conf
systemctl reload nginx

rm -rf /opt/netai /var/www/netai
```

客户端直接删除程序目录与桌面快捷方式即可。

## 安装后检查清单

| 检查项 | 命令 / 操作 | 期望 |
|---|---|---|
| 服务运行 | `systemctl is-active netai-backend` | `active` |
| 模型配置 | `curl http://127.0.0.1:8101/api/health` | `key_configured: true` |
| 网页可访问 | 浏览器打开 `http://<IP>:8009/` | 显示界面 |
| 客户端连接 | 设置里显示「本地代理已连接」 | 绿点 |
| 设备连接 | 设备列表圆点变绿 | 已连接 |
| CLI 可用 | 输入 `display clock` | 返回时间 |
| 拓扑 | 等待 20~30 秒 | 出现连线 |
