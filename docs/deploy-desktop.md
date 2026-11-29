# 客户端部署（Windows）

> 推荐使用一键脚本，见 [安装指南](install.md)。

## 系统要求

- Windows 10 / 11（64 位）
- Edge 或 Chrome（用于应用窗口）
- 无需安装 Python

## 一键安装

```powershell
# 解压后在程序目录执行
powershell -ExecutionPolicy Bypass -File scripts\install-client.ps1 -Server http://192.168.1.100:8009 -Startup -Launch
```

脚本动作：

1. 检查服务端可达性（`/api/health`）
2. 写入 `_internal/web/config.js`
3. 创建桌面快捷方式
4. 可选加入开机启动
5. 可选立即启动

## 手动安装

1. 解压 `NetAI-Desktop-win64.zip` 到固定目录
2. 编辑 `_internal/web/config.js`：

```js
window.__NETAI_CONFIG__ = {
  apiBase: "http://192.168.1.100:8009"
}
```

3. 双击 `NetAI-Desktop.exe`

> 黑窗口是运行日志与服务进程，**不能关闭**，关掉等于停止界面与设备代理。

4. 应用内 **设置 → 设备连接方式 → 本地代理**

## 目录说明

```text
NetAI-Desktop.exe        启动器
_internal/
  web/                   前端页面（可改 config.js）
  netai_agent.py         设备代理源码
  _internal/...          Python 运行时与依赖
netai-desktop.log        启动失败时的日志
```

## 开机自启

一键脚本加 `-Startup` 参数，或手动：

```text
Win+R → shell:startup → 放入 NetAI-Desktop.exe 快捷方式
```

## 排错

| 现象 | 处理 |
|---|---|
| 双击没反应 | 看同目录 `netai-desktop.log` |
| 端口占用 | 关闭已有 NetAI 窗口；8790 / 8787 不能重复占用 |
| 杀毒误报 | 程序目录加入信任区（PyInstaller 常见误报） |
| 界面不弹窗 | 浏览器访问 `http://127.0.0.1:8790/` |
| 设备连不上 | 确认本地代理模式、eNSP 已启动、端口一致 |

## 打包分发

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-release.ps1
```

产物 `NetAI-Desktop-win64.zip` 可直接分发。注意必须整目录分发，不能只拷 exe。
