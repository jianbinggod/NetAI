# 构建说明

## 环境要求

| 用途 | 依赖 |
|---|---|
| 前端 | Node.js 18+ |
| 客户端 | Python 3.10+、PyInstaller、netmiko、pyserial |
| 服务端 | Python 3.10+ |

## 一键构建客户端

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-release.ps1
```

产物：

```text
desktop/dist/NetAI-Desktop/      可运行目录
NetAI-Desktop-win64.zip          分发包
```

## 分步构建

### 1. 前端

```bash
cd frontend
npm install
npm run build
```

产物 `frontend/dist`：`index.html` + `assets/` + `config.js`。

`config.js` 是运行时配置，部署后可直接改，无需重新构建。

### 2. 同步到客户端目录

```bash
rm -rf desktop/web
cp -r frontend/dist desktop/web
```

### 3. 打包 exe

```bash
cd desktop
pip install pyinstaller netmiko pyserial
pyinstaller --noconfirm --onedir --name NetAI-Desktop \
  --add-data "web;web" \
  --add-data "netai_agent.py;." \
  --hidden-import netai_agent \
  --hidden-import netmiko \
  --hidden-import serial \
  --collect-all netmiko \
  --collect-all serial \
  desktop.py
```

> 必须使用 `--collect-all netmiko --collect-all serial`：
> 这两个库在函数内部导入，PyInstaller 静态分析抓不到。

## 客户端工作原理

`desktop.py` 启动时：

1. 用标准库 `http.server` 在 `127.0.0.1:8790` 托管 `web/` 静态页面
2. 导入 `netai_agent`，在 `127.0.0.1:8787` 启动设备代理
3. 用 Edge / Chrome 的 `--app` 模式打开界面（不可用时退回默认浏览器）

页面加载时自动设置：

```js
localStorage.setItem("netai.agent", JSON.stringify({
  enabled: true,
  url: "http://127.0.0.1:8787"
}))
```

用户无需手动切换模式。

## 服务端源码要点

| 文件 | 作用 |
|---|---|
| `app/main.py` | HTTP 接口 |
| `app/agent_chat.py` | 智能体提示词、模型调用、重试 |
| `app/inventory.py` | 设备清单合并 |
| `app/device_store.py` | 设备增删改 |
| `app/topology.py` | 拓扑推断 |
| `app/drivers/` | telnet / ssh / console / mock 驱动 |

## 常见改动位置

| 想改什么 | 改哪里 |
|---|---|
| AI 行为 / 提示词 | `backend/app/agent_chat.py` 的 `SYSTEM_PROMPT` |
| 界面布局 | `frontend/src/App.jsx` |
| 界面配色 | `frontend/src/style.css` |
| 设备连接逻辑 | `desktop/netai_agent.py` |
| 连接时自动执行的命令 | `netai_agent.py` 的 `_prepare_device` |

## 调试

服务端：

```bash
cd backend
./.venv/bin/python -m uvicorn app.main:app --reload --port 8101
```

前端：

```bash
cd frontend
npm run dev
```

开发模式下一键启动：`bash scripts/dev-setup.sh --run`。
