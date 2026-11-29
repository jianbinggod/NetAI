# 维护与升级

## 查看状态

```bash
# 后端
systemctl status netai-backend
tail -f /var/log/netai-backend.log

# nginx
systemctl status nginx
tail -f /var/log/nginx/error.log
```

桌面版：黑窗口输出，或同目录 `netai-desktop.log`。

## 重启

```bash
systemctl restart netai-backend
systemctl reload nginx
```

桌面版：关掉窗口重新双击。

## 备份

必须备份的只有三处：

```bash
tar czf /root/netai-backup-$(date +%F).tar.gz \
    /opt/netai/backend/.env \
    /opt/netai/backend/devices.yaml \
    /opt/netai/backend/data
```

| 内容 | 说明 |
|---|---|
| `.env` | 模型 API Key |
| `devices.yaml` | 内置设备清单 |
| `data/` | 界面添加的设备 + 删除记录 |

## 恢复

解压覆盖回原位置，然后：

```bash
systemctl restart netai-backend
```

## 升级

1. 备份（见上）
2. 用新的 `backend/app` 覆盖 `/opt/netai/backend/app`
3. 用新的 `frontend-dist` 覆盖 `/var/www/netai`
4. 重启服务
5. 客户端用新的 zip 替换

> 不要覆盖 `.env`、`devices.yaml`、`data/`。

## 迁移到新服务器

1. 新服务器按 [服务器部署](deploy-server.md) 安装
2. 旧服务器备份文件拷过去解压到对应位置
3. 客户端 `config.js` 的 `apiBase` 改成新服务器地址
4. 重启

## 日志级别

后端日志在当前是 INFO 级别，关键事件前缀：

| 前缀 | 含义 |
|---|---|
| `[auto-connect]` | 启动时自动连接设备 |
| `[chat]` | 一次模型调用（设备数、消息数、最后用户输入） |
| `[chat-error]` | 模型调用异常 |
| `[chat-retry]` | 模型调用重试 |
| `[topology]` | 拓扑采集结果（每台设备 LLDP/OSPF/STP 数据量 + 生成链路） |
