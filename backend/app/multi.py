import json

import httpx

from . import settings_store
from .drivers import get_driver
from .executor import run_plan
from .inventory import get_device
from .planner import _extract_json, sanitize_plan
from .runs import runs
from .schemas import DevicePlan, MultiPlan, Plan

SYSTEM_PROMPT = """你是资深网络工程师，负责为多台设备生成协同配置计划。

输出要求：只输出一个 JSON 对象，不要 markdown 代码块，不要任何解释文字。

JSON 结构：
{
  "intent": "一句话复述用户意图",
  "summary": "整体方案摘要",
  "risk": "low|medium|high",
  "order": ["设备id", "..."],
  "plans": [
    {
      "device_id": "设备id",
      "summary": "该设备要做什么",
      "steps": [{"title": "步骤名", "commands": ["命令1"]}],
      "verify": ["验证命令"],
      "rollback": ["回滚命令"]
    }
  ],
  "warnings": ["跨设备注意事项"]
}

规则：
1. order 决定执行顺序，必须按依赖关系：接入层 → 汇聚层 → 核心层。
   上游设备依赖下游时（如 trunk 放行 VLAN），后执行的设备要先在 order 里。
2. 每台设备的 plans 只包含它自己该做的事，不要重复配置别的设备。
3. 华为 VRP：进入配置视图 system-view；进接口 interface X；退回 quit。
4. 命令必须逐条完整、可直接下发，禁止合并成一行。
5. 不要输出 save、y、n 等保存或交互确认命令，保存由执行器统一完成。
6. 严禁生成 reboot、reset saved-configuration、format、delete /force 等破坏性命令。
7. 每台设备的 rollback 必须能撤销该设备 steps 的影响，按相反顺序给出。
8. verify 使用 display 类命令。
9. 设备之间如果存在链路/协议依赖，必须在 warnings 里说明先后原因。
"""


def _device_block(dev: dict, cfg: str) -> str:
    body = cfg.strip()
    if len(body) > 1800:
        body = body[:1800] + "\n...(已截断)"
    return (
        "### 设备 " + dev["id"]
        + "\n名称: " + dev.get("name", dev["id"])
        + " | 厂商: " + dev.get("vendor", "huawei")
        + " | 站点: " + dev.get("site", "-")
        + "\n当前配置:\n" + body
    )


def _sanitize(dp: DevicePlan) -> DevicePlan:
    p = Plan(device_id=dp.device_id, steps=dp.steps, verify=dp.verify, rollback=dp.rollback)
    p = sanitize_plan(p)
    return DevicePlan(
        device_id=dp.device_id,
        summary=dp.summary,
        steps=p.steps,
        verify=p.verify,
        rollback=p.rollback,
        warnings=dp.warnings,
    )


async def make_multi_plan(
    devices: list[dict], configs: dict[str, str], instruction: str
) -> tuple[MultiPlan, str]:
    conf = settings_store.current()
    if not conf["llm_api_key"]:
        raise RuntimeError("未配置 API Key，请在设置里填写")

    blocks = "\n\n".join(_device_block(d, configs.get(d["id"], "")) for d in devices)
    user_msg = blocks + "\n\n用户需求: " + instruction.strip()

    url = str(conf["llm_base_url"]).rstrip("/") + "/chat/completions"
    payload = {
        "model": conf["llm_model"],
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
        "temperature": 0.1,
        "stream": False,
    }
    headers = {
        "Authorization": "Bearer " + str(conf["llm_api_key"]),
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(timeout=180.0) as client:
        resp = await client.post(url, json=payload, headers=headers)
        if resp.status_code >= 400:
            raise RuntimeError("模型接口 " + str(resp.status_code) + ": " + resp.text[:300])
        data = resp.json()

    content = data["choices"][0]["message"]["content"]
    obj = _extract_json(content)
    plan = MultiPlan(**obj)

    allowed = {d["id"] for d in devices}
    plan.plans = [p for p in plan.plans if p.device_id in allowed]
    plan.plans = [_sanitize(p) for p in plan.plans]

    ordered = [d for d in plan.order if d in allowed]
    for p in plan.plans:
        if p.device_id not in ordered:
            ordered.append(p.device_id)
    plan.order = ordered

    if not plan.intent:
        plan.intent = instruction.strip()[:200]
    return plan, content


async def run_multi(
    inventory_path: str,
    multi: MultiPlan,
    dry_run: bool = True,
    run_id: str = "",
):
    """按 order 逐台执行；任一设备失败则倒序回滚已改动的设备。"""
    by_id = multi.by_device()
    order = [d for d in multi.order if d in by_id] or list(by_id.keys())
    total = len(order)

    def cancelled() -> bool:
        return bool(run_id) and runs.cancelled(run_id)

    yield {
        "type": "multi_start",
        "devices": total,
        "order": order,
        "dry_run": dry_run,
        "progress": {"current": 0, "total": total},
    }

    touched: list[tuple[dict, Plan]] = []
    ok_all = True

    for idx, did in enumerate(order):
        if cancelled():
            yield {"type": "cancelled", "message": "已终止（跨设备）"}
            ok_all = False
            break

        dev = get_device(inventory_path, did)
        dp = by_id.get(did)
        if not dev or dp is None:
            yield {"type": "error", "message": "设备或计划缺失: " + str(did)}
            ok_all = False
            break

        plan = Plan(
            device_id=did,
            intent=multi.intent,
            summary=dp.summary,
            risk=multi.risk,
            steps=dp.steps,
            verify=dp.verify,
            rollback=dp.rollback,
            warnings=dp.warnings,
        )

        yield {
            "type": "device_start",
            "device": did,
            "name": dev.get("name", did),
            "index": idx + 1,
            "total": total,
            "progress": {"current": idx, "total": total},
        }

        ok = True
        async for ev in run_plan(
            dev, plan, dry_run, run_id + ":" + did if run_id else "", auto_rollback=False
        ):
            t = ev.get("type")
            if t == "start":
                continue
            if t == "done":
                ok = bool(ev.get("ok"))
                continue
            ev["device"] = did
            yield ev

        touched.append((dev, plan))
        yield {
            "type": "device_done",
            "device": did,
            "ok": ok,
            "progress": {"current": idx + 1, "total": total},
        }

        if not ok:
            ok_all = False
            break

    if not ok_all and touched:
        yield {"type": "multi_rollback", "message": "开始跨设备回滚（倒序）"}
        for dev, plan in reversed(touched):
            if not plan.rollback:
                yield {"type": "warn", "device": dev["id"], "message": "该设备无回滚命令，需人工核对"}
                continue
            yield {"type": "device_rollback_start", "device": dev["id"]}
            drv = get_driver(dev)
            try:
                await drv.connect()
                try:
                    await drv.run("return")
                except Exception:
                    pass
                for cmd in plan.rollback:
                    try:
                        out = await drv.run(cmd)
                        yield {"type": "rollback", "device": dev["id"], "cmd": cmd, "out": out[:500], "ok": True}
                    except Exception as exc:  # noqa: BLE001
                        yield {"type": "rollback", "device": dev["id"], "cmd": cmd, "out": str(exc)[:300], "ok": False}
            except Exception as exc:  # noqa: BLE001
                yield {"type": "error", "device": dev["id"], "message": "回滚连接失败: " + str(exc)}
            finally:
                try:
                    await drv.close()
                except Exception:
                    pass

    if run_id:
        runs.finish(run_id)
    yield {
        "type": "multi_done",
        "ok": ok_all,
        "progress": {"current": total if ok_all else len(touched), "total": total},
    }
