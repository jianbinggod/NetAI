import json
from pathlib import Path

from . import inventory
from .config import settings
from .drivers import get_driver

STORE_PATH = inventory.CUSTOM_PATH

ALLOWED_DRIVERS = {"mock", "netmiko", "ssh", "telnet", "console"}
DRIVER_PORTS = {"mock": 22, "netmiko": 22, "ssh": 22, "telnet": 23, "console": 4001}


def load() -> list[dict]:
    return inventory.custom_devices()


def _save(items: list[dict]) -> None:
    STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STORE_PATH.write_text(json.dumps(items, ensure_ascii=False, indent=2), "utf-8")
    inventory.invalidate()


def validate(dev: dict) -> str:
    did = str(dev.get("id") or "").strip()
    if not did:
        return "缺少设备 ID"
    if any(ch in did for ch in " \t/\\?#"):
        return "设备 ID 不能包含空格或 / \\ ? #"
    if not str(dev.get("host") or "").strip():
        return "缺少设备地址"
    if dev.get("driver") not in ALLOWED_DRIVERS:
        return "驱动需为 mock / netmiko / telnet / console"
    return ""


def upsert(dev: dict) -> dict:
    err = validate(dev)
    if err:
        raise ValueError(err)

    dev = dict(dev)
    dev["id"] = str(dev["id"]).strip()
    # 名称留空时回落到 ID，避免列表里出现空白行
    dev["name"] = str(dev.get("name") or "").strip() or dev["id"]
    dev.setdefault("vendor", "huawei")
    if not dev.get("port"):
        dev["port"] = DRIVER_PORTS.get(dev["driver"], 22)

    # 之前删过的设备再次保存时，必须解除隐藏，否则列表里看不到
    try:
        inventory.unhide(dev["id"])
    except Exception:  # noqa: BLE001
        pass
    inventory.invalidate()

    items = load()
    for i, d in enumerate(items):
        if d.get("id") == dev["id"]:
            if not dev.get("password") and d.get("password"):
                dev["password"] = d["password"]
            items[i] = dev
            break
    else:
        items.append(dev)
    _save(items)
    return dev


def remove(device_id: str) -> bool:
    """删除设备：真正从清单里移除（devices.yaml + 自定义列表），不再只做隐藏。"""
    removed = False
    try:
        removed = inventory.delete(device_id, settings.inventory_path)
    except Exception:  # noqa: BLE001
        removed = False
    # 自定义列表也清一遍，双保险
    items = load()
    kept = [d for d in items if d.get("id") != device_id]
    if len(kept) != len(items):
        _save(kept)
        removed = True
    inventory.invalidate()
    return removed


async def test_device(dev: dict) -> dict:
    """用给定配置真连一次，不落库。"""
    driver = get_driver(dev)
    try:
        await driver.connect()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": str(exc)[:300]}
    try:
        vendor = str(dev.get("vendor") or "huawei").lower()
        if vendor == "linux":
            cmd = "uname -a"
        elif vendor == "cisco":
            cmd = "show version"
        else:
            cmd = "display version"
        out = await driver.run(cmd)
        lines = [x for x in (out or "").splitlines() if x.strip()]
        return {"ok": True, "message": "连接成功", "sample": (lines[0][:120] if lines else "")}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": str(exc)[:300]}
    finally:
        try:
            await driver.close()
        except Exception:
            pass
