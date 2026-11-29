# 快速开始

> 这篇是给第一次接触的人的。**全程只需要复制粘贴**，不需要懂 Linux。
> 一共 6 步，大约 15 分钟。

---

## 开始前，确认你有这些

| 需要的 | 说明 | 没有怎么办 |
|---|---|---|
| 一台 Linux 服务器 | Ubuntu / CentOS / Debian 都行，能上网 | 云服务商买一台最便宜的即可 |
| 服务器 root 密码 | 安装服务要用 | 云服务器控制台能看到 |
| 一台 Windows 电脑 | Win10 / Win11 | - |
| DeepSeek API Key | 模型调用凭证，注册时充值 1 元即可 | 见第 2 步 |

---

## 第 1 步：安装服务端

### 1.1 连接服务器

在 Windows 上按 `Win + R`，输入 `powershell`，回车。然后输入：

```powershell
ssh root@你的服务器IP
```

> 把 `你的服务器IP` 换成真实地址，例如 `ssh root@192.168.1.100`

它会问 `Are you sure you want to continue connecting?`，输入 `yes` 回车。
然后输入服务器密码（**输入时屏幕不显示，是正常的**），回车。

看到类似 `root@xxx:~#` 就说明登录成功了。

### 1.2 复制下面三行，一次性粘贴回车

```bash
git clone https://github.com/jianbinggod/NetAI.git
cd NetAI
sudo bash scripts/install-server.sh 8009 /opt/netai
```

> 粘贴方法：在 PowerShell 窗口里点右键即粘贴（或 Ctrl+Shift+V）。

接下来会自动跑 1~3 分钟，看到大量输出是正常的。
最后出现 **安装完成** 字样就成功了。

### 1.3 如果提示找不到 git

说明服务器没装 git，先执行对应命令再重试：

```bash
# Ubuntu / Debian
apt update && apt install -y git

# CentOS / Rocky
yum install -y git
```

---

## 第 2 步：申请 DeepSeek API Key

1. 打开 <https://platform.deepseek.com/>
2. 注册并登录
3. 左侧 **API Keys** → **创建 API Key**
4. 复制 `sk-` 开头的那串字符，先粘到记事本里

> 新账号需要充值，最低 1 元即可，够测试很久。

---

## 第 3 步：把 Key 填进服务器

回到服务器终端（第 1 步的窗口），复制下面这行，
**把 `sk-你的key` 换成你刚才复制的那串**，然后回车：

```bash
sudo sed -i 's|^LLM_API_KEY=.*|LLM_API_KEY=sk-你的key|' /opt/netai/backend/.env
```

再复制下面两行，重启并检查：

```bash
sudo systemctl restart netai-backend
curl http://127.0.0.1:8101/api/health
```

看到返回内容里有 **`"key_configured":true`** 就说明配置成功了。

<details>
<summary>看不到 key_configured 或返回报错？点这里</summary>

用编辑器手动改：

```bash
nano /opt/netai/backend/.env
```

找到 `LLM_API_KEY=` 这一行，把 Key 粘到等号后面，然后
`Ctrl+O` 回车保存，`Ctrl+X` 退出。再执行：

```bash
systemctl restart netai-backend
```

</details>

---

## 第 4 步：浏览器打开网页

在 Windows 浏览器地址栏输入：

```text
http://你的服务器IP:8009/
```

看到深色界面和三栏布局就成功了。

<details>
<summary>打不开网页？点这里排查</summary>

**① 服务是否在跑**（服务器终端执行）：

```bash
systemctl status netai-backend
```

要看到绿色的 `active (running)`。

**② 端口是否在监听**：

```bash
ss -lntp | grep 8009
```

**③ 防火墙**：

```bash
# CentOS / Rocky
firewall-cmd --add-port=8009/tcp --permanent && firewall-cmd --reload

# Ubuntu
ufw allow 8009/tcp
```

**④ 云服务器安全组**：登录云厂商控制台，在「安全组 / 防火墙」里
放行 TCP **8009** 端口。

</details>

---

## 第 5 步：安装 Windows 客户端

### 5.1 下载

打开 <https://github.com/jianbinggod/NetAI/releases/latest>，
下载 **NetAI-Desktop-win64.zip**。

### 5.2 解压

解压到固定目录，例如 `D:\NetAI`（**不要放在下载文件夹**）。

### 5.3 一键安装

1. 进入 `D:\NetAI` 文件夹
2. 在地址栏输入 `powershell` 回车（会在这个目录打开 PowerShell）
3. 复制下面这行，**把 IP 换成你的服务器 IP**，回车：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install-client.ps1 -Server http://你的服务器IP:8009 -Startup -Launch
```

它会自动：检查服务器连通 → 写入配置 → 建桌面快捷方式 → 加开机启动 → 启动程序。

> 如果提示「无法加载文件，因为在此系统上禁止运行脚本」，
> 说明第 3 步没带 `-ExecutionPolicy Bypass`，请完整复制上面整行。

---

## 第 6 步：第一次使用

### 6.1 确认模式

应用窗口打开后，点右上角 **设置**：

- 设备连接方式：选 **本地代理**
- 代理地址：保持默认 `http://127.0.0.1:8787`
- 看到「本地代理已连接」即可

### 6.2 添加一台设备

点左栏设备区域的 **＋ 添加**，按下面填写（以 eNSP 为例）：

| 字段 | 填什么 |
|---|---|
| 设备 ID | `SW1` |
| 名称 | `交换机1` |
| 厂商 | `huawei` |
| 驱动 | `Telnet` |
| 地址 | `127.0.0.1` |
| 端口 | eNSP 里设备对应的端口，例如 `2003` |
| 用户名/密码 | 模拟器留空 |

点 **测试连接** → 成功 → **保存**。

### 6.3 说一句话试试

在中间 AI 输入框里输入：

```text
在 SW1 上创建 VLAN 50
```

回车。右边 CLI 会实时显示执行的命令。

### 6.4 看拓扑

连接设备后等 20~30 秒，左上角会自动画出设备连接关系。

> 没有 eNSP 和真实设备？添加设备时驱动选 **Mock**，
> 可以离线体验界面和对话流程。

---

## 常用命令备查

在服务器终端执行：

```bash
# 查看状态
systemctl status netai-backend

# 重启
systemctl restart netai-backend

# 看日志（Ctrl+C 退出）
tail -f /var/log/netai-backend.log

# 健康检查
curl http://127.0.0.1:8101/api/health
```

---

## 遇到问题对照表

| 现象 | 先执行这个 | 说明 |
|---|---|---|
| 网页打不开 | `systemctl status netai-backend` | 服务没起来，看日志 |
| AI 回答「模型调用失败」 | `curl http://127.0.0.1:8101/api/health` | `key_configured` 是否为 true |
| 客户端提示连不上服务器 | 浏览器访问 `http://IP:8009/` | 确认地址、端口、防火墙 |
| 设备连不上 | 设置里看是否「本地代理已连接」 | eNSP 是否启动、端口是否对 |
| 拓扑没有连线 | 等待 30 秒后点 ⟳ | 设备要开启 LLDP |
| 脚本报「禁止运行脚本」 | 检查命令是否带 `-ExecutionPolicy Bypass` | 完整复制整行 |

仍解决不了？看 [常见问题](faq.md)，或在仓库提 Issue。

---

## 升级到新版本

服务器：

```bash
cd NetAI && git pull
sudo bash scripts/install-server.sh 8009 /opt/netai
```

> 不会覆盖你的 `.env`、设备清单和数据。

客户端：重新下载新版 zip，解压覆盖，重新执行第 5.3 步。

---

## 卸载

服务器：

```bash
systemctl disable --now netai-backend
rm -f /etc/systemd/system/netai-backend.service /etc/nginx/conf.d/netai.conf
systemctl daemon-reload && systemctl reload nginx
rm -rf /opt/netai /var/www/netai
```

客户端：删除程序目录和桌面快捷方式即可。
