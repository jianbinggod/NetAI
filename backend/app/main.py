import json

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import device_store, history, settings_store
from .config import settings
from .drivers import get_driver
from .executor import run_plan
from .format import annotate
from .inventory import get_device, public_list
from .multi import make_multi_plan, run_multi
from .planner import make_plan, sanitize_plan
from .agent_chat import ChatRequest, run_chat
from .preflight import PreflightRequest, detect_plan_errors
from .review import ReviewRequest, review_plan
from .topology import build_topology
from .safety import check_plan
from .schemas import (
    ExecuteMultiRequest,
    ExecuteRequest,
    MultiPlanRequest,
    Plan,
    PlanRequest,
    PlanResponse,
)
from .runs import runs
from .sessions import manager

app = FastAPI(title="NetAI", version="0.2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class DeviceRef(BaseModel):
    device_id: str


class CliRequest(BaseModel):
    device_id: str
    command: str


class SettingsPatch(BaseModel):
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_api_key: str | None = None
    ui_progress: bool | None = None
    ui_compact: bool | None = None
    ai_review: bool | None = None


class CancelRequest(BaseModel):
    run_id: str


class DevicePayload(BaseModel):
    id: str
    name: str = ""
    vendor: str = "huawei"
    driver: str = "mock"
    host: str = ""
    port: int = 0
    username: str = ""
    password: str = ""
    device_type: str = ""
    site: str = ""
    console: dict | None = None


def _device_or_404(device_id: str) -> dict:
    dev = get_device(settings.inventory_path, device_id)
    if not dev:
        raise HTTPException(status_code=404, detail="设备不存在")
    return dev


async def _read_config(dev: dict) -> str:
    driver = get_driver(dev)
    try:
        await driver.connect()
        return await driver.snapshot()
    finally:
        try:
            await driver.close()
        except Exception:
            pass


@app.get("/api/health")
async def health() -> dict:
    return {
        "ok": True,
        "model": settings.llm_model,
        "base_url": settings.llm_base_url,
        "key_configured": bool(settings.llm_api_key),
        "allow_execute": settings.allow_execute,
        "dry_run_default": settings.dry_run_default,
        "sessions": manager.status(),
    }


@app.get("/api/devices")
async def devices() -> list[dict]:
    return [d.model_dump() for d in public_list(settings.inventory_path)]


@app.post("/api/devices")
async def save_device(payload: DevicePayload) -> dict:
    dev = payload.model_dump()
    if not dev.get("console"):
        dev.pop("console", None)
    try:
        saved = device_store.upsert(dev)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "device": saved}


@app.delete("/api/devices/{device_id}")
async def delete_device(device_id: str) -> dict:
    """删除设备：内置设备也真删（从 devices.yaml 移除），不再只做隐藏。"""
    existed = any(
        str(getattr(d, "id", "")) == device_id for d in public_list(settings.inventory_path)
    )
    if not existed:
        raise HTTPException(status_code=404, detail="设备不存在")
    device_store.remove(device_id)
    return {"ok": True, "device_id": device_id}


@app.post("/api/devices/test")
async def test_device(payload: DevicePayload) -> dict:
    dev = payload.model_dump()
    if not dev.get("console"):
        dev.pop("console", None)
    return await device_store.test_device(dev)


@app.get("/api/devices/{device_id}/config")
async def device_config(device_id: str) -> dict:
    dev = _device_or_404(device_id)
    try:
        cfg = await _read_config(dev)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail="连接设备失败: " + str(exc)) from exc
    return {"device_id": device_id, "config": cfg}


# ---------------- CLI 会话 ----------------
@app.post("/api/cli/connect")
async def cli_connect(ref: DeviceRef) -> dict:
    dev = _device_or_404(ref.device_id)
    ok, msg = await manager.connect(dev)
    if ok:
        history.add(dev["id"], dev.get("name", ""), "connect", "建立连接", msg, True)
    return {"ok": ok, "message": msg}


@app.post("/api/cli/disconnect")
async def cli_disconnect(ref: DeviceRef) -> dict:
    ok = await manager.disconnect(ref.device_id)
    return {"ok": ok}


@app.post("/api/cli")
async def cli_exec(req: CliRequest) -> dict:
    dev = _device_or_404(req.device_id)
    cmd = req.command.strip()
    if not cmd:
        raise HTTPException(status_code=400, detail="命令不能为空")
    ok, out = await manager.exec(dev, cmd)
    history.add(dev["id"], dev.get("name", ""), "cli", cmd, out[:4000], ok)
    return {"ok": ok, "command": cmd, "output": out}


# ---------------- 历史 ----------------
class RecordRequest(BaseModel):
    device_id: str
    device_name: str = ""
    kind: str = "exec"
    title: str = ""
    detail: str = ""
    ok: bool = True


class FormatRequest(BaseModel):
    event: dict


@app.post("/api/format")
async def format_event(req: FormatRequest) -> dict:
    """本地代理模式：前端执行后把原始事件发来，由后端统一渲染文案。"""
    compact = bool(settings_store.current()["ui_compact"])
    ev = annotate(dict(req.event), compact=compact)
    return {"level": ev.get("level"), "display": ev.get("display")}


@app.get("/api/devices/{device_id}/credentials")
async def device_credentials(device_id: str) -> dict:
    """本地代理需要完整连接参数时用。仅限内网可信环境。"""
    dev = _device_or_404(device_id)
    return {
        "driver": dev.get("driver", "mock"),
        "host": dev.get("host", ""),
        "port": dev.get("port", 22),
        "username": dev.get("username", ""),
        "password": dev.get("password", ""),
        "device_type": dev.get("device_type", ""),
        "vendor": dev.get("vendor", "huawei"),
        "console": dev.get("console") or {},
    }


@app.post("/api/history/record")
async def record_history(req: RecordRequest) -> dict:
    """本地代理模式：前端执行完后回传记录。"""
    rid = history.add(
        req.device_id, req.device_name, req.kind, req.title[:200], req.detail[:8000], req.ok
    )
    return {"ok": True, "id": rid}


@app.get("/api/history")
async def get_history(device_id: str | None = None, limit: int = 100) -> list[dict]:
    return history.list_events(device_id, min(limit, 500))


@app.delete("/api/history")
async def clear_history(device_id: str | None = None) -> dict:
    return {"deleted": history.clear(device_id)}


# ---------------- AI 规划与执行 ----------------
@app.post("/api/plan")
async def create_plan(req: PlanRequest) -> dict:
    dev = _device_or_404(req.device_id)
    if not req.instruction.strip():
        raise HTTPException(status_code=400, detail="指令不能为空")

    if req.config is not None:
        cfg = req.config
    else:
        try:
            cfg = await _read_config(dev)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail="连接设备失败: " + str(exc)) from exc

    try:
        plan, raw = await make_plan(dev, cfg, req.instruction)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail="生成计划失败: " + str(exc)) from exc

    plan = sanitize_plan(plan)
    findings, blocked = check_plan(plan)

    detail = "\n".join(c for s in plan.steps for c in s.commands)
    history.add(
        dev["id"],
        dev.get("name", ""),
        "plan",
        req.instruction.strip(),
        detail[:4000],
        not blocked,
    )
    return PlanResponse(plan=plan, findings=findings, blocked=blocked, raw_model_output=raw).model_dump()


@app.post("/api/plan/multi")
async def create_multi_plan(req: MultiPlanRequest) -> dict:
    if not req.instruction.strip():
        raise HTTPException(status_code=400, detail="指令不能为空")
    ids = [i for i in dict.fromkeys(req.device_ids) if i]
    if len(ids) < 2:
        raise HTTPException(status_code=400, detail="至少选择两台设备")

    devices = [_device_or_404(i) for i in ids]
    configs: dict[str, str] = {}
    if req.configs:
        configs = {k: v for k, v in req.configs.items() if k in ids}
    for d in devices:
        if d["id"] in configs:
            continue
        try:
            configs[d["id"]] = await _read_config(d)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail="读取 " + d["id"] + " 配置失败: " + str(exc)) from exc

    try:
        plan, raw = await make_multi_plan(devices, configs, req.instruction)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail="生成计划失败: " + str(exc)) from exc

    findings = []
    blocked = False
    for dp in plan.plans:
        sub = Plan(device_id=dp.device_id, steps=dp.steps, verify=dp.verify, rollback=dp.rollback)
        fs, b = check_plan(sub)
        for f in fs:
            item = f.model_dump()
            item["device_id"] = dp.device_id
            findings.append(item)
        blocked = blocked or b

    detail = "\n".join(
        "[" + dp.device_id + "] " + " ; ".join(c for s in dp.steps for c in s.commands)
        for dp in plan.plans
    )
    history.add(",".join(ids), "多设备", "plan", req.instruction.strip()[:200], detail[:4000], not blocked)

    return {
        "plan": plan.model_dump(),
        "findings": findings,
        "blocked": blocked,
        "raw_model_output": raw,
    }


@app.post("/api/execute/multi")
async def execute_multi(req: ExecuteMultiRequest) -> StreamingResponse:
    if not req.dry_run and not settings.allow_execute:
        raise HTTPException(status_code=403, detail="后端已禁用写操作（ALLOW_EXECUTE=false）")

    if not req.dry_run:
        reasons = []
        for dp in req.plan.plans:
            sub = Plan(device_id=dp.device_id, steps=dp.steps, verify=dp.verify, rollback=dp.rollback)
            fs, b = check_plan(sub)
            if b:
                reasons.extend(f.reason for f in fs if f.level == "deny")
        if reasons:
            raise HTTPException(status_code=400, detail="计划被安全策略阻断: " + "; ".join(reasons))

    async def gen():
        texts: list[str] = []
        ok = False
        compact = bool(settings_store.current()["ui_compact"])
        async for event in run_multi(settings.inventory_path, req.plan, req.dry_run, req.run_id):
            ev = annotate(event, compact=compact)
            texts.append(str(ev.get("display", "")))
            if ev.get("type") == "multi_done":
                ok = bool(ev.get("ok"))
            yield "data: " + json.dumps(ev, ensure_ascii=False) + "\n\n"
        yield "data: [DONE]\n\n"

        kind = "dryrun" if req.dry_run else "exec"
        title = ("跨设备 " + str(len(req.plan.plans)) + " 台 · " + (req.plan.summary or req.plan.intent))[:200]
        history.add(",".join(req.devices), "多设备", kind, title, "\n".join(texts)[:8000], ok)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/preflight")
async def preflight(req: PreflightRequest) -> dict:
    """执行前预检：返回会与设备现有配置冲突的命令。"""
    items = detect_plan_errors(req.config, req.plan)
    return {"conflicts": items, "needs_confirm": bool(items)}


class TopoRequest(BaseModel):
    configs: dict[str, str] = Field(default_factory=dict)
    lldp: dict[str, str] = Field(default_factory=dict)
    ospf: dict[str, str] = Field(default_factory=dict)
    stp: dict[str, str] = Field(default_factory=dict)


@app.post("/api/topology")
async def topology(req: TopoRequest) -> dict:
    """根据各设备配置里的接口描述自动推断互连。"""
    items = public_list(settings.inventory_path)
    cfg: dict[str, str] = {}
    lldp: dict[str, str] = dict(req.lldp or {})
    unreachable = []

    for info in items:
        if info.id in req.configs and req.configs[info.id]:
            cfg[info.id] = req.configs[info.id]
            continue
        dev = get_device(settings.inventory_path, info.id)
        if not dev:
            continue
        try:
            cfg[info.id] = await _read_config(dev)
        except Exception:
            cfg[info.id] = ""
            unreachable.append(info.id)

    # 服务端能连到的设备，顺手取一次 LLDP / OSPF / STP
    ospf: dict[str, str] = dict(req.ospf or {})
    stp: dict[str, str] = dict(req.stp or {})
    for info in items:
        if info.id in lldp and info.id in ospf and info.id in stp:
            continue
        dev = get_device(settings.inventory_path, info.id)
        if not dev:
            continue
        cisco = info.vendor == "cisco"
        cmds = {
            "lldp": "show lldp neighbors" if cisco else "display lldp neighbor brief",
            "ospf": "show ip ospf neighbor" if cisco else "display ospf peer brief",
            "stp": "show spanning-tree" if cisco else "display stp brief",
        }
        try:
            driver = get_driver(dev)
            await driver.connect()
            try:
                for key, cmd in cmds.items():
                    bucket = {"lldp": lldp, "ospf": ospf, "stp": stp}[key]
                    if info.id in bucket:
                        continue
                    try:
                        bucket[info.id] = await driver.run(cmd)
                    except Exception:
                        pass
            finally:
                await driver.close()
        except Exception:
            pass

    protocols = {
        i.id: {"ospf": ospf.get(i.id, ""), "stp": stp.get(i.id, "")} for i in items
    }
    topo = build_topology([i.model_dump() for i in items], cfg, lldp, protocols)

    print(
        "[topology] "
        + " ".join(
            i.id
            + "(lldp=" + str(len(lldp.get(i.id, "")))
            + ",ospf=" + str(len(ospf.get(i.id, "")))
            + ",stp=" + str(len(stp.get(i.id, "")))
            + ",cfg=" + str(len(cfg.get(i.id, ""))) + ")"
            for i in items
        )
        + " -> "
        + ", ".join(l["from_key"] + "-" + l["to_key"] + ":" + l["source"] for l in topo["links"]),
        flush=True,
    )
    return {**topo, "unreachable": unreachable}


@app.post("/api/chat")
async def chat(req: ChatRequest) -> dict:
    """智能体对话：模型可返回工具调用，由前端在设备上执行后回传。"""
    ctxs = []
    if req.devices:
        for d in req.devices:
            dev = get_device(settings.inventory_path, d.id)
            if not dev:
                continue
            ctxs.append(
                {
                    "id": d.id,
                    "name": dev.get("name", d.id),
                    "links": dev.get("links") or [],
                    "config": d.config or "",
                    "ospf": d.ospf,
                    "stp": d.stp,
                }
            )
    elif req.device_id:
        dev = _device_or_404(req.device_id)
        ctxs.append(
            {
                "id": req.device_id,
                "name": dev.get("name", req.device_id),
                "links": dev.get("links") or [],
                "config": req.config or "",
            }
        )

    if not ctxs:
        return {"ok": False, "error": "没有可用设备", "content": "", "tool_calls": []}

    last_user = ""
    for m in reversed(req.messages):
        if m.role == "user":
            last_user = (m.content or "")[:120]
            break
    print(
        "[chat] devices=" + ",".join(c["id"] for c in ctxs)
        + " msgs=" + str(len(req.messages))
        + " last_user=" + repr(last_user),
        flush=True,
    )

    try:
        return {"ok": True, **(await run_chat(ctxs, req))}
    except Exception as exc:  # noqa: BLE001
        import traceback as _tb

        print("[chat-error] " + type(exc).__name__ + ": " + str(exc)[:500], flush=True)
        _tb.print_exc()
        detail = str(exc).strip() or (type(exc).__name__ + "（无详细信息）")
        return {"ok": False, "error": detail[:300], "content": "", "tool_calls": []}


@app.post("/api/review")
async def review(req: ReviewRequest) -> dict:
    """AI 审查：找出计划里的问题并给优化建议。"""
    dev = _device_or_404(req.device_id)
    cfg = req.config
    if not cfg:
        try:
            cfg = await _read_config(dev)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": "读取设备配置失败: " + str(exc)[:200], "problems": [], "suggestions": []}
    try:
        result = await review_plan(dev, cfg, req.plan, req.instruction)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:300], "problems": [], "suggestions": []}
    return {"ok": True, **result}


@app.post("/api/execute/cancel")
async def cancel_run(req: CancelRequest) -> dict:
    ok = runs.cancel(req.run_id)
    return {"ok": ok, "message": "已发送终止信号" if ok else "任务不存在或已结束"}


@app.get("/api/settings")
async def get_settings() -> dict:
    return settings_store.public()


@app.put("/api/settings")
async def update_settings(patch: SettingsPatch) -> dict:
    settings_store.save(patch.model_dump(exclude_none=True))
    return settings_store.public()


@app.post("/api/settings/test")
async def test_settings() -> dict:
    return await settings_store.test_connection()


@app.post("/api/execute")
async def execute(req: ExecuteRequest) -> StreamingResponse:
    dev = _device_or_404(req.device_id)
    if not req.dry_run and not settings.allow_execute:
        raise HTTPException(status_code=403, detail="后端已禁用写操作（ALLOW_EXECUTE=false）")

    findings, blocked = check_plan(req.plan)
    if blocked and not req.dry_run:
        reasons = "; ".join(f.reason for f in findings if f.level == "deny")
        raise HTTPException(status_code=400, detail="计划被安全策略阻断: " + reasons)

    async def gen():
        texts: list[str] = []
        ok = False
        compact = bool(settings_store.current()["ui_compact"])
        async for event in run_plan(dev, req.plan, req.dry_run, req.run_id):
            ev = annotate(event, compact=compact)
            texts.append(str(ev.get("display", "")))
            if ev.get("type") == "done":
                ok = bool(ev.get("ok"))
            yield "data: " + json.dumps(ev, ensure_ascii=False) + "\n\n"
        yield "data: [DONE]\n\n"

        kind = "dryrun" if req.dry_run else "exec"
        title = (req.plan.summary or req.plan.intent or "配置变更")[:200]
        history.add(dev["id"], dev.get("name", ""), kind, title, "\n".join(texts)[:8000], ok)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
