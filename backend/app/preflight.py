import re

from pydantic import BaseModel

from .schemas import Plan


class PreflightRequest(BaseModel):
    device_id: str
    config: str = ""
    plan: Plan


def _parse_interfaces(config: str) -> dict:
    """从当前配置里抽取接口名 -> 已配置 IP。"""
    out: dict = {}
    cur = None
    for line in (config or "").splitlines():
        s = line.strip()
        m = re.match(r"^interface\s+(\S+)$", s, re.I)
        if m:
            cur = m.group(1)
            out.setdefault(cur, {})
            continue
        if cur:
            m = re.match(r"^ip address\s+(\S+)\s+\S+", s, re.I)
            if m:
                out[cur]["ip"] = m.group(1)
    return out


def detect_plan_errors(config: str, plan: Plan) -> list[dict]:
    """执行前预检：找出会与现有配置冲突的命令。"""
    ifaces = _parse_interfaces(config)
    out: list[dict] = []
    cur_if = None

    for step in plan.steps:
        for cmd in step.commands:
            s = cmd.strip()

            m = re.match(r"^interface\s+(\S+)$", s, re.I)
            if m:
                cur_if = m.group(1)
                continue

            m = re.match(r"^ip address\s+(\S+)\s+\S+", s, re.I)
            if m and cur_if:
                old = ifaces.get(cur_if, {}).get("ip")
                if not old:
                    continue
                new = m.group(1)
                if old == new:
                    out.append(
                        {
                            "command": s,
                            "target": cur_if,
                            "reason": "接口 " + cur_if + " 已经配置了 " + old,
                            "effect": "该命令会被设备拒绝（The address already exists）",
                            "remedy": "skip",
                        }
                    )
                else:
                    out.append(
                        {
                            "command": s,
                            "target": cur_if,
                            "reason": "接口 " + cur_if + " 当前 IP 是 " + old,
                            "effect": "将被覆盖为 " + new,
                            "remedy": "undo ip address",
                        }
                    )
    return out
