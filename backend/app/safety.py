import re

from .schemas import Finding, Plan

# 命中即阻断：这些命令一执行就可能让设备失联或丢配置
DENY_RULES: list[tuple[str, str]] = [
    (r"\breboot\b", "重启设备会中断全部业务"),
    (r"\breset\s+saved-configuration\b", "会清空启动配置文件"),
    (r"\breset\s+all\b", "恢复出厂设置"),
    (r"\bformat\s+\S+", "格式化存储介质"),
    (r"\bdelete\s+\S*\s*/force\b", "强制删除文件"),
    (r"\bundo\s+startup\b", "清除下次启动配置"),
    (r"\brollback\s+configuration\b", "外部回滚会覆盖当前配置"),
    (r"\bstartup\s+saved-configuration\b", "改写启动配置来源"),
]

# 命中仅告警：需要人确认风险
WARN_RULES: list[tuple[str, str]] = [
    (r"^\s*shutdown\s*$", "关闭接口可能中断链路"),
    (r"\bundo\s+interface\s+\S+", "删除接口会丢失该口全部配置"),
    (r"ip\s+route-static\s+0\.0\.0\.0", "修改默认路由可能导致断网"),
    (r"\bacl\s+(number|name)\b", "ACL 变更会影响穿越流量"),
    (r"user-interface", "变更登录配置可能导致无法再登录"),
    (r"\bundo\s+ip\s+route-static\b", "删除路由条目"),
    (r"\bip\s+address\s+", "修改三层地址会影响可达性"),
    (r"\bshutdown\b", "包含 shutdown，确认接口范围"),
]


def check_plan(plan: Plan) -> tuple[list[Finding], bool]:
    findings: list[Finding] = []
    blocked = False

    for cmd in plan.all_commands():
        text = cmd.strip()
        if not text:
            continue
        for pattern, reason in DENY_RULES:
            if re.search(pattern, text, re.IGNORECASE):
                findings.append(Finding(level="deny", command=text, reason=reason))
                blocked = True
                break
        else:
            for pattern, reason in WARN_RULES:
                if re.search(pattern, text, re.IGNORECASE):
                    findings.append(Finding(level="warn", command=text, reason=reason))
                    break

    if not plan.steps:
        findings.append(
            Finding(level="warn", command="", reason="计划为空：没有需要执行的命令（只读需求可忽略）")
        )

    if plan.risk == "high":
        findings.append(Finding(level="warn", command="", reason="模型自评为高风险变更"))

    return findings, blocked
