import json

import httpx
from pydantic import BaseModel

from . import settings_store
from .safety import check_plan
from .schemas import Plan, Step
from .topology import parse_ospf, parse_stp

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_config",
            "description": "读取某台设备的当前运行配置",
            "parameters": {
                "type": "object",
                "properties": {
                    "device": {"type": "string", "description": "设备 id，必须是设备清单里的"},
                },
                "required": ["device"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "exec_commands",
            "description": "在指定设备上按顺序执行一组命令并返回输出",
            "parameters": {
                "type": "object",
                "properties": {
                    "device": {"type": "string", "description": "目标设备 id"},
                    "commands": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "要执行的命令，逐条列出，不要合并",
                    },
                    "purpose": {"type": "string", "description": "这组命令的目的，一句话"},
                    "risk": {
                        "type": "string",
                        "enum": ["low", "medium", "high"],
                        "description": "风险自评：只读=low；改配置可回滚=low/medium；影响业务=high",
                    },
                },
                "required": ["device", "commands", "purpose", "risk"],
            },
        },
    },
]

SYSTEM_PROMPT = """你是网络运维智能体，负责管理一组华为设备。

可用工具：
- read_config(device)：读某台设备配置
- exec_commands(device, commands, purpose, risk)：在某台设备上执行命令

工作规则：
1. 只操作下面清单里列出的设备，device 参数必须用清单里的 id。
2. 只读命令（display/show）risk 填 low，可直接调用。
3. 修改类命令：low=新增不影响现网；medium=改现有配置；high=可能中断业务。
4. 跨设备变更要考虑顺序：先改下游（接入）再改上游（汇聚/核心），并在回答里说明顺序。
5. 执行后核对结果，用自然语言总结，不要只贴原始输出。
6. AR 路由器物理口是三层口，不要用 port link-type 这类二层命令。
7. 回答用中文，简洁。
8. 自主执行，不要向用户提问、不要请求确认、不要说「需要我继续吗」。
   任务没做完就继续调用工具，全部完成后再统一总结。
9. 命令报错时自己判断原因（视图不对 / 语法不对 / 设备不支持），
   修正后重试，最多换 2 种写法；不要失败一次就停下来问用户。
10. 不要要求用户回复「继续」，一次对话内把任务做完。

{devices}

{topology}
"""


class ChatMessage(BaseModel):
    role: str
    content: str = ""
    tool_call_id: str = ""
    name: str = ""
    tool_calls: list[dict] = []


class DeviceCtx(BaseModel):
    id: str
    name: str = ""
    links: list[dict] = []
    config: str = ""
    ospf: str = ""
    stp: str = ""


class ChatRequest(BaseModel):
    messages: list[ChatMessage]
    device_id: str = ""
    config: str = ""
    devices: list[DeviceCtx] = []


PER_DEVICE_LIMIT = 6000
TOTAL_LIMIT = 24000


def build_context(devices: list[dict]) -> tuple[str, str]:
    budget = TOTAL_LIMIT
    lines = ["设备清单："]
    for d in devices:
        links = []
        for lk in d.get("links") or []:
            links.append(str(lk.get("local_port", "?")) + " ↔ " + str(lk.get("to")) + ":" + str(lk.get("remote_port", "?")))
        lines.append(
            "- " + d["id"] + "（" + d.get("name", d["id"]) + "）"
            + ("；链路 " + "，".join(links) if links else "")
        )

        o = parse_ospf(d.get("ospf") or "")
        if o.get("rid"):
            lines.append(
                "  OSPF: Router ID " + o["rid"] + "，邻居 "
                + ", ".join(p["rid"] + "(" + p["state"] + ")" for p in o["peers"][:6])
            )
        st = parse_stp(d.get("stp") or "")
        if st:
            root = "ROOT" not in {p["role"] for p in st}
            lines.append(
                "  STP: " + str(len(st)) + " 个端口，" + ("本机是根桥" if root else "非根桥")
                + "；" + ", ".join(p["port"] + "=" + p["role"] + "/" + p["state"] for p in st[:5])
            )

        cfg = (d.get("config") or "").strip()
        if cfg:
            limit = min(PER_DEVICE_LIMIT, max(budget, 800))
            if len(cfg) > limit:
                cfg = cfg[:limit] + "\n...(已截断)"
            budget -= len(cfg)
            lines.append("  当前配置：\n" + "\n".join("    " + x for x in cfg.splitlines()))

    topo = ["拓扑："]
    for d in devices:
        for lk in d.get("links") or []:
            topo.append(
                "  " + d["id"] + " ←" + str(lk.get("local_port")) + "→ " + str(lk.get("to"))
            )
    if len(topo) == 1:
        topo.append("  （未配置链路信息）")

    return "\n".join(lines), "\n".join(topo)


def classify(name: str, args: dict, allowed: set) -> dict:
    device = str(args.get("device") or "")
    if device and device not in allowed:
        return {
            "level": "high",
            "blocked": True,
            "auto": False,
            "findings": [{"level": "deny", "command": "", "reason": "设备 " + device + " 不在清单里"}],
        }

    if name == "read_config":
        return {"level": "low", "blocked": False, "auto": True, "findings": []}

    commands = args.get("commands") or []
    declared = str(args.get("risk") or "low").lower()
    sub = Plan(device_id=device, risk=declared, steps=[Step(title="", commands=commands)])
    findings, blocked = check_plan(sub)

    read_only = all(str(c).strip().lower().startswith(("display", "show")) for c in commands if c)
    level = "low" if read_only else declared
    auto = (level == "low") and not blocked and all(f.level != "warn" for f in findings)

    return {
        "level": level,
        "blocked": blocked,
        "auto": auto,
        "findings": [f.model_dump() for f in findings],
    }


async def run_chat(devices: list[dict], req: ChatRequest) -> dict:
    conf = settings_store.current()
    if not conf["llm_api_key"]:
        raise RuntimeError("未配置 API Key")

    ctx, topo = build_context(devices)
    system = SYSTEM_PROMPT.replace("{devices}", ctx).replace("{topology}", topo)
    allowed = {d["id"] for d in devices}

    messages = [{"role": "system", "content": system}]
    for m in req.messages:
        if m.role == "tool":
            messages.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content})
            continue
        item = {"role": m.role, "content": m.content}
        if m.role == "assistant" and m.tool_calls:
            item["tool_calls"] = m.tool_calls
        messages.append(item)

    url = str(conf["llm_base_url"]).rstrip("/") + "/chat/completions"
    payload = {
        "model": conf["llm_model"],
        "messages": messages,
        "tools": TOOLS,
        "temperature": 0.2,
        "stream": False,
    }
    headers = {
        "Authorization": "Bearer " + str(conf["llm_api_key"]),
        "Content-Type": "application/json",
    }

    # 网络抖动（ConnectError）在跨公网调用时很常见：
    # 传输层重试 3 次 + 外层再重试 2 次，避免一次握手失败就整轮对话中断。
    transport = httpx.AsyncHTTPTransport(retries=3)
    last_exc = None
    data = None
    async with httpx.AsyncClient(timeout=180.0, transport=transport) as client:
        for attempt in range(3):
            try:
                resp = await client.post(url, json=payload, headers=headers)
                if resp.status_code >= 400:
                    raise RuntimeError(
                        "模型接口 " + str(resp.status_code) + ": " + resp.text[:300]
                    )
                data = resp.json()
                break
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_exc = exc
                cause = ""
                try:
                    cause = str(exc.__cause__ or "")[:200]
                except Exception:  # noqa: BLE001
                    pass
                print(
                    "[chat-retry] attempt=" + str(attempt + 1)
                    + " " + type(exc).__name__ + " "
                    + (str(exc) or cause or "(no message)"),
                    flush=True,
                )
                if attempt < 2:
                    import asyncio as _asyncio

                    await _asyncio.sleep(1.5 * (attempt + 1))

    if data is None:
        reason = ""
        if last_exc is not None:
            reason = (str(last_exc) or str(last_exc.__cause__ or "") or type(last_exc).__name__)
        raise RuntimeError("模型接口连接失败（已重试 3 次）: " + (reason or "网络不可达")[:200])

    msg = data["choices"][0]["message"]
    content = msg.get("content") or ""
    raw_calls = msg.get("tool_calls") or []

    calls = []
    for tc in raw_calls:
        fn = tc.get("function", {})
        name = fn.get("name", "")
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        calls.append(
            {
                "id": tc.get("id", ""),
                "name": name,
                "args": args,
                "risk": classify(name, args, allowed),
                "raw": tc,
            }
        )

    return {"content": content, "tool_calls": calls}
