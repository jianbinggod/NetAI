<p align="center">
  <img src="assets/banner.svg" alt="NetAI" width="100%">
</p>

<p align="center">
  <a href="https://github.com/jianbinggod/NetAI/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/jianbinggod/NetAI/ci.yml?branch=main&label=CI&logo=github" alt="CI"></a>
  <a href="https://github.com/jianbinggod/NetAI/releases/latest"><img src="https://img.shields.io/github/v/release/jianbinggod/NetAI?label=release&color=2ea44f" alt="Release"></a>
  <a href="https://github.com/jianbinggod/NetAI/stargazers"><img src="https://img.shields.io/github/stars/jianbinggod/NetAI?label=stars" alt="Stars"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/node-18%2B-339933?logo=node.js&logoColor=white" alt="Node">
  <img src="https://img.shields.io/badge/license-MIT-3da639" alt="License">
</p>

<p align="center">
  <b>说一句话，配好一台设备。</b><br>
  <sub>自然语言驱动的华为交换机 / 路由器配置工具</sub>
</p>

---

## 效果预览

<p align="center">
  <img src="assets/ui-preview.svg" alt="界面预览" width="100%">
</p>

<p align="center"><sub>左：拓扑与设备 · 中：AI 对话 · 右：实时 CLI</sub></p>

```console
you › 在 SW4 上创建 VLAN 50，配 Vlanif50 地址 10.50.0.1/24

netai › 读取 SW4 当前配置 …
netai › 创建 VLAN 50 → 进入 Vlanif50 → 配置地址
netai › 下发完成，回读校验 …

netai › 已完成：VLAN 50 已创建，Vlanif50 地址 10.50.0.1/24 已生效
```

## 快速开始

### 1. 安装服务端（Linux）

```bash
git clone https://github.com/jianbinggod/NetAI.git
cd NetAI
sudo bash scripts/install-server.sh 8009 /opt/netai
```

脚本自动完成：依赖安装、systemd 开机自启、nginx 站点、防火墙放行。

### 2. 填写模型 Key

```bash
sudo sed -i "s|^LLM_API_KEY=.*|LLM_API_KEY=sk-你的key|" /opt/netai/backend/.env
sudo systemctl restart netai-backend
```

浏览器打开 `http://<服务器IP>:8009/`，能看到界面即成功。

### 3. 安装客户端（Windows）

下载 [最新版本](https://github.com/jianbinggod/NetAI/releases/latest) 并解压，
在程序目录打开 PowerShell 后执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install-client.ps1 -Server http://<服务器IP>:8009 -Startup -Launch
```

### 4. 切换本地代理

应用内：**设置 → 设备连接方式 → 本地代理**

### 5. 添加设备并开始

点击 **＋ 添加** 填写设备地址与端口，保存后即可在对话框输入需求。

## 工作原理

```mermaid
sequenceDiagram
  autonumber
  participant U as 用户
  participant C as 客户端
  participant S as 服务端
  participant M as 大模型
  participant D as 设备

  U->>C: 描述需求
  C->>D: 读取设备配置
  C->>S: 提交需求与配置
  S->>M: 请求配置计划
  M-->>S: 返回工具调用
  S-->>C: 下发命令
  C->>D: 执行命令
  D-->>C: 返回结果
  C->>S: 回传结果
  S->>M: 继续推理
  M-->>S: 任务完成
  S-->>C: 生成总结
  C-->>U: 中文结论
```

<details>
<summary><b>部署架构</b></summary>

```mermaid
flowchart LR
  subgraph W["Windows 客户端"]
    UI["界面 :8790"]
    AG["设备代理 :8787"]
  end

  subgraph L["Linux 服务器"]
    NG["nginx :8009"]
    API["FastAPI + LLM :8101"]
  end

  DEV["eNSP / 真实设备"]

  UI -->|/api| NG
  NG --> API
  AG -->|telnet / ssh| DEV
```

</details>

## 文档

| 文档 | 内容 |
|:--|:--|
| [🚀 小白教程](docs/quickstart.md) | 从零开始，全程复制粘贴 |
| [📦 安装指南](docs/install.md) | 一键安装、升级、卸载 |
| [✨ 功能详解](docs/features.md) | 每项能力的原理与用法 |
| [📖 使用手册](docs/usage.md) | 界面、CLI、对话、拓扑、工作流 |
| [🏗 架构说明](docs/architecture.md) | 组件职责、端口、数据流 |
| [🐧 服务端部署](docs/deploy-server.md) | systemd、nginx 细节 |
| [🪟 客户端部署](docs/deploy-desktop.md) | Windows 分发 |
| [🔧 构建说明](docs/build.md) | 从源码构建 |
| [❓ 常见问题](docs/faq.md) | 故障排查 |
| [🛠 维护升级](docs/maintenance.md) | 备份、升级、迁移 |

## 功能亮点

| 功能 | 一句话说明 |
|---|---|
| 自然语言配置 | 说需求，自动翻译成设备命令并下发 |
| 自主执行 | 不弹确认框，出错自己换写法重试 |
| 真实 CLI | 右侧就是设备命令行，支持历史与补全 |
| 拓扑发现 | 自动采集 LLDP / OSPF / STP 生成连接图 |
| 分离部署 | 服务端只调模型，客户端只连设备 |
| 开箱即用 | 一行命令装服务端，一行命令配客户端 |

### 自然语言配置

把需求说成人话，系统翻译成设备命令并校验结果。

```text
创建 VLAN 30，把 1-4 口划进去
给 SW2 的 Vlanif10 配 10.10.0.1/24
SW1 和 SW2 之间配 Eth-Trunk，放行 VLAN 10 20
AR1 上配 OSPF，宣告 192.168.1.0/24
查一下 AR1 为什么 ping 不通 SW3
```

### 自主执行

不需要逐步确认，模型自己把任务做完。

| 机制 | 说明 |
|---|---|
| 自动下发 | 不弹确认框，风险等级只记日志 |
| 出错重试 | 分析原因后换写法重试，最多两次 |
| 自动继续 | 模型想中途询问时自动催促继续 |
| 多轮工具 | 单次对话最多 24 轮工具调用 |
| 上下文控制 | 工具输出回传时截断到 1500 字 |

### 真实 CLI

右侧面板是真正的设备命令行，不是模拟。

| 能力 | 说明 |
|---|---|
| 命令历史 | `↑` `↓` 翻阅 |
| Tab 补全 | 基于历史命令补全 |
| 分页 | 自动处理 `---- More ----` |
| 中断 | `Ctrl+C` 终止当前命令 |
| 多会话 | 每台设备独立会话 |

智能体执行的命令会实时同步到这里，跨设备带 `[设备ID]` 前缀。

### 拓扑发现

连接设备后自动采集 LLDP / OSPF / STP，生成连接关系图。

- 点击节点可将设备带入对话
- 图例区分实测链路与推断链路
- 默认 20~30 秒生成，可手动刷新

### 分离部署

```text
服务器：只调模型，不接触设备
客户端：只连设备，不接触密钥
```

模型 Key 只存在服务端；设备只需现场电脑可达。

### 开箱即用

| 脚本 | 作用 |
|---|---|
| `install-server.sh` | 依赖 + systemd + nginx + 防火墙 |
| `install-client.ps1` | 配置 + 快捷方式 + 开机自启 |
| `dev-setup.sh` | 开发环境一键准备 |
| `build-release.ps1` | 客户端一键打包 |

## 支持矩阵

| 类别 | 支持 |
|---|---|
| 设备厂商 | 华为（VRP）、思科（IOS）及兼容设备 |
| 连接方式 | Telnet · SSH（netmiko）· 串口 · Mock |
| 模拟器 | eNSP |
| 服务端系统 | CentOS 7+ · Rocky · Ubuntu 20.04+ · Debian 11+ |
| 客户端系统 | Windows 10 / 11（64 位） |
| 模型接口 | 任何 OpenAI 兼容接口（默认 DeepSeek） |

## 安装

| 端 | 命令 |
|---|---|
| Linux 服务端 | `sudo bash scripts/install-server.sh [端口] [目录]` |
| Windows 客户端 | `powershell -ExecutionPolicy Bypass -File scripts\install-client.ps1 -Server <地址>` |
| 开发环境 | `bash scripts/dev-setup.sh --run` |
| 构建客户端 | `powershell -ExecutionPolicy Bypass -File scripts\build-release.ps1` |

**环境要求**：服务端 Python 3.10+、nginx（可选）；客户端无需安装 Python。

完整步骤见 [安装指南](docs/install.md)。

## 目录结构

```text
backend/            FastAPI 服务端
  app/                接口 · 智能体 · 拓扑 · 设备驱动
frontend/           React 界面
desktop/            Windows 客户端外壳与设备代理
scripts/            安装与构建脚本
docs/               文档
config.example/     配置样例
.github/            CI · Release · Issue/PR 模板
```

## 配置

服务端配置文件 `backend/.env`：

```ini
LLM_API_KEY=sk-xxxxxxxx
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-chat
ALLOW_EXECUTE=true
DRY_RUN_DEFAULT=true
```

| 变量 | 说明 |
|---|---|
| `LLM_API_KEY` | 模型 API Key，必填 |
| `LLM_BASE_URL` | 兼容接口地址 |
| `LLM_MODEL` | 模型名称 |
| `ALLOW_EXECUTE` | 是否允许下发配置 |
| `DRY_RUN_DEFAULT` | 默认试运行，不落配置 |

客户端配置文件 `_internal/web/config.js`：

```js
window.__NETAI_CONFIG__ = {
  apiBase: "http://192.168.1.100:8009"
}
```

## 常见问题

<details>
<summary>设备连不上怎么办？</summary>

1. 确认设置里是「本地代理」模式
2. 确认 eNSP 设备已启动
3. 确认设备端口与 eNSP 分配一致
4. 双击设备可修改端口

</details>

<details>
<summary>AI 不响应怎么办？</summary>

```bash
curl http://127.0.0.1:8101/api/health
```

检查 `key_configured` 是否为 `true`，不是则填写 `.env` 并重启服务。

</details>

<details>
<summary>拓扑没有连线怎么办？</summary>

设备未开启 LLDP。客户端连接时会自动尝试开启，也可手动执行：

```text
system-view
lldp enable
return
```

</details>

更多见 [常见问题](docs/faq.md)。

## 参与贡献

```bash
git checkout -b feat/your-feature
git commit -m "feat: 说明改动"
git push origin feat/your-feature
```

CI 会检查服务端导入与前端构建；Issue / PR 模板见 `.github/`。

## 许可证

MIT © 2026 NetAI

<p align="center">
  <sub>如果这个项目对你有帮助，可以点个 ⭐</sub>
</p>
