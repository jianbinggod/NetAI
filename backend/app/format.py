"""把执行事件转成前端可直接渲染的文本，前端不再做任何拼装。"""

LEVELS = {
    "start": "info",
    "snapshot": "muted",
    "step": "ok",
    "verify": "ok",
    "save": "ok",
    "note": "muted",
    "warn": "warn",
    "error": "error",
    "rollback_start": "warn",
    "rollback": "warn",
    "done": "ok",
    "multi_start": "info",
    "device_start": "info",
    "device_done": "ok",
    "device_rollback_start": "warn",
    "multi_rollback": "warn",
    "multi_done": "ok",
}


def annotate(ev: dict, compact: bool = False) -> dict:
    """给事件补上 level 与 display（展示文本）。

    compact=True 时省略命令明细与输出内容，只保留主干。
    """
    t = ev.get("type", "")
    level = LEVELS.get(t, "muted")
    lines: list[str] = []

    if t == "start":
        mode = "试运行" if ev.get("dry_run") else "下发"
        lines.append("开始" + mode + " · " + str(ev.get("steps", 0)) + " 个步骤")
    elif t == "snapshot":
        n = len(str(ev.get("output", "")).splitlines())
        lines.append("已读取当前配置快照（" + str(n) + " 行）")
    elif t == "step":
        ok = ev.get("ok", True)
        level = "ok" if ok else "error"
        lines.append(("▶ " if ok else "✗ ") + "步骤 " + str(ev.get("index", 0) + 1) + "：" + str(ev.get("title", "")))
        results = ev.get("results", [])
        if compact:
            lines.append("  " + str(len(results)) + " 条命令已执行")
        else:
            for r in results:
                lines.append("  $ " + str(r.get("cmd", "")))
                out = str(r.get("out", "")).strip()
                if out:
                    for ln in out.splitlines():
                        lines.append("    " + ln)
    elif t == "verify":
        ok = ev.get("ok", True)
        level = "ok" if ok else "error"
        lines.append(("✓ " if ok else "✗ ") + "验证 " + str(ev.get("cmd", "")))
        out = str(ev.get("out", "")).strip()
        if out and not compact:
            for ln in out.splitlines()[:12]:
                lines.append("  " + ln)
    elif t == "save":
        tail = [x for x in str(ev.get("output", "")).splitlines() if x.strip()]
        lines.append("保存配置：" + (tail[-1] if tail else "完成"))
    elif t == "note":
        lines.append(str(ev.get("message", "")))
    elif t == "warn":
        lines.append("⚠ " + str(ev.get("message", "")))
    elif t == "error":
        lines.append("✗ " + str(ev.get("message", "")))
    elif t == "rollback_start":
        lines.append("开始回滚：" + " ; ".join(ev.get("commands", [])))
    elif t == "rollback":
        ok = ev.get("ok", True)
        level = "warn" if ok else "error"
        lines.append(("↺ " if ok else "✗ ") + "回滚 " + str(ev.get("cmd", "")))
    elif t == "done":
        ok = ev.get("ok", False)
        level = "ok" if ok else "error"
        lines.append("执行完成" if ok else "执行失败")
    elif t == "multi_start":
        mode = "试运行" if ev.get("dry_run") else "下发"
        lines.append("跨设备" + mode + " · " + str(ev.get("devices", 0)) + " 台设备")
        lines.append("顺序：" + " → ".join(ev.get("order", [])))
    elif t == "device_start":
        lines.append("┌─ " + str(ev.get("index", "")) + "/" + str(ev.get("total", "")) + " " + str(ev.get("name", "")))
    elif t == "device_done":
        ok = ev.get("ok", False)
        level = "ok" if ok else "error"
        lines.append(("└─ " + str(ev.get("device", "")) + " 完成") if ok else ("└─ " + str(ev.get("device", "")) + " 失败"))
    elif t == "device_rollback_start":
        lines.append("回滚设备 " + str(ev.get("device", "")))
    elif t == "multi_rollback":
        lines.append("⚠ " + str(ev.get("message", "")))
    elif t == "multi_done":
        ok = ev.get("ok", False)
        level = "ok" if ok else "error"
        lines.append("跨设备编排完成" if ok else "跨设备编排失败")
    else:
        lines.append(str(ev))

    ev["level"] = level
    ev["display"] = "\n".join(lines)
    return ev
