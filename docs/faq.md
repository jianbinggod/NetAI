# 常见问题

## 页面能打开，但 AI 不响应

**原因**：服务器 `.env` 没有 `LLM_API_KEY`，或服务器访问不了模型接口。

```bash
curl http://127.0.0.1:8101/api/health
# 看 key_configured 是否为 true
```

**解决**：填 Key 后 `systemctl restart netai-backend`。

## 提示「模型调用失败」

跨公网偶发连接失败。后端已内置三层重试：

1. HTTP 传输层重试 3 次
2. 服务端业务层重试 3 次（带退避）
3. 前端再重试 2 次

若仍失败，查看 `/var/log/netai-backend.log` 中的 `[chat-error]`。

## 设备连不上（Connection refused）

1. eNSP 中设备是否已启动（绿色）
2. 设置里是否为「本地代理」模式
3. 设备清单端口是否与 eNSP 分配一致

> eNSP 重启后端口会重新分配，需要核对。界面里双击设备即可改端口。

## 拓扑只有孤立圆点，没有连线

设备未开启 LLDP。

本地代理连接设备时会自动开启（华为设备）。也可手动：

```
system-view
lldp enable
return
```

另外需等待 20~30 秒让 LLDP 收敛，再点 ⟳ 刷新。

## CLI 敲命令没有输出

1. 看右侧是否有「（无输出）」提示
2. 确认当前设备已连接（圆点绿色）
3. 换 `display clock` 试一下
4. 黑窗口是否被关掉（代理停了）

## 命令报 `Unrecognized command found at '^' position`

通常是命令打在了错误的视图：

| 视图 | 提示符 | 可执行 |
|---|---|---|
| 用户视图 | `<SW4>` | `system-view`、`display` |
| 系统视图 | `[SW4]` | `vlan`、`interface`、`quit` |

代理已对 `system-view` / `quit` 做幂等处理，重复发送不会报错或掉线。

## 桌面版闪退

1. 端口 8790 / 8787 被占用 → 关掉已有的 NetAI 窗口
2. 查看同目录 `netai-desktop.log`
3. 杀毒软件可能删除了 `_internal` 内文件

## 服务器重启后要手动启动吗

不需要。systemd 已启用开机自启：

```bash
systemctl is-enabled netai-backend   # 应为 enabled
```

## 删除设备后加回来不显示

当前版本删除即真删除，重新添加会正常显示。

如果遇到列表不刷新，按 F5 刷新页面。
