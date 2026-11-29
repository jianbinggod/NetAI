from typing import AsyncIterator

from .drivers import DeviceError, get_driver
from .planner import sanitize_plan
from .runs import runs
from .schemas import Plan


async def run_plan(
    device: dict, plan: Plan, dry_run: bool = True, run_id: str = "", auto_rollback: bool = True
) -> AsyncIterator[dict]:
    """逐步执行计划，以事件流产出。支持中途终止与进度上报。"""
    plan = sanitize_plan(plan)
    total = len(plan.steps)

    def cancelled() -> bool:
        return bool(run_id) and runs.cancelled(run_id)

    def progress(current: int) -> dict:
        return {"current": current, "total": total}

    if run_id:
        runs.start(run_id)

    driver = get_driver(device)

    try:
        yield {"type": "start", "device": device["id"], "dry_run": dry_run, "steps": total, "progress": progress(0)}

        try:
            await driver.connect()
        except Exception as exc:  # noqa: BLE001
            yield {"type": "error", "message": "连接设备失败: " + str(exc)}
            yield {"type": "done", "ok": False}
            return

        try:
            snapshot = await driver.snapshot()
        except Exception as exc:  # noqa: BLE001
            yield {"type": "error", "message": "读取当前配置失败: " + str(exc)}
            yield {"type": "done", "ok": False}
            return

        yield {"type": "snapshot", "output": snapshot[:6000]}

        if dry_run:
            completed = 0
            for idx, step in enumerate(plan.steps):
                if cancelled():
                    yield {"type": "cancelled", "message": "已终止试运行"}
                    yield {"type": "done", "ok": False, "progress": progress(idx)}
                    return
                yield {
                    "type": "step",
                    "index": idx,
                    "title": step.title,
                    "results": [
                        {"cmd": c, "out": "(试运行，未下发)", "ok": True} for c in step.commands
                    ],
                    "ok": True,
                    "progress": progress(idx + 1),
                }
                completed = idx + 1
            yield {"type": "done", "ok": True, "dry_run": True, "progress": progress(completed)}
            return

        ok = True
        aborted = False
        completed = 0

        for idx, step in enumerate(plan.steps):
            if cancelled():
                aborted = True
                break

            results = []
            step_ok = True
            for cmd in step.commands:
                if cancelled():
                    aborted = True
                    break
                try:
                    out = await driver.run(cmd)
                    results.append({"cmd": cmd, "out": out[:2000], "ok": True})
                except DeviceError as exc:
                    results.append({"cmd": cmd, "out": str(exc), "ok": False})
                    step_ok = False
                    break

            yield {
                "type": "step",
                "index": idx,
                "title": step.title,
                "results": results,
                "ok": step_ok and not aborted,
                "progress": progress(idx + 1),
            }

            completed = idx if aborted else idx + 1

            if not step_ok or aborted:
                ok = False
                break

        if aborted:
            yield {"type": "warn", "message": "已终止，设备配置可能停在中间状态，请人工核对"}
        elif ok:
            for cmd in plan.verify:
                if cancelled():
                    ok = False
                    yield {"type": "warn", "message": "验证阶段被终止"}
                    break
                try:
                    out = await driver.run(cmd)
                    yield {"type": "verify", "cmd": cmd, "out": out[:4000], "ok": True}
                except DeviceError as exc:
                    yield {"type": "verify", "cmd": cmd, "out": str(exc), "ok": False}

            if ok:
                read_only = all(
                    c.strip().lower().startswith(("display", "show"))
                    for c in plan.all_commands()
                )
                if read_only:
                    yield {"type": "note", "message": "计划全部为只读命令，跳过保存"}
                else:
                    try:
                        # save 只在用户视图有效，先退回
                        try:
                            await driver.run("return")
                        except DeviceError:
                            pass
                        saved = await driver.save()
                        yield {"type": "save", "output": saved[:1000]}
                    except DeviceError as exc:
                        yield {"type": "error", "message": "保存配置失败: " + str(exc)}
                        ok = False
        else:
            if plan.rollback and auto_rollback:
                try:
                    await driver.run("return")
                except DeviceError:
                    pass
                yield {"type": "rollback_start", "commands": plan.rollback}
                for cmd in plan.rollback:
                    try:
                        out = await driver.run(cmd)
                        yield {"type": "rollback", "cmd": cmd, "out": out[:1000], "ok": True}
                    except DeviceError as exc:
                        yield {"type": "rollback", "cmd": cmd, "out": str(exc), "ok": False}
            else:
                yield {"type": "warn", "message": "执行失败且计划无回滚命令，请人工核对设备状态"}

        yield {"type": "done", "ok": ok and not aborted, "progress": progress(completed)}
    finally:
        try:
            await driver.close()
        except Exception:
            pass
        if run_id:
            runs.finish(run_id)
