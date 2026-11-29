# 发布与版本管理

## 推送到 GitHub

```bash
git remote add origin https://github.com/jianbinggod/NetAI.git
git branch -M main
git push -u origin main
```

也可以推送到 Gitee：

```bash
git remote add origin https://gitee.com/<用户名>/netai.git
git push -u origin main
```

## 日常提交

```bash
git add -A
git commit -m "feat: 说明改动"
git push
```

## 发布版本

打 tag 会触发 GitHub Actions，在 Windows 环境自动构建客户端并生成 Release：

```bash
git tag -a v1.0.0 -m "NetAI v1.0.0"
git push origin v1.0.0
```

## 提交前检查

- 不提交 `backend/.env`（含 API Key）
- 不提交 `backend/data/`（运行时设备数据）
- 不提交 `node_modules/`、`__pycache__/`、构建产物

以上规则已写入 `.gitignore`。

## 分支与 CI

| 分支 | 用途 |
|---|---|
| `main` | 稳定分支，CI 必须通过 |
| `feat/*` | 功能分支，通过 PR 合并 |

CI 会执行服务端导入检查与前端构建，见 `.github/workflows/ci.yml`。
