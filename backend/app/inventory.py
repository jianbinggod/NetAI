import json
from pathlib import Path

import yaml

from .schemas import DeviceInfo

_CACHE: dict | None = None

CUSTOM_PATH = Path(__file__).resolve().parents[1] / "data" / "devices.json"
DELETED_PATH = Path(__file__).resolve().parents[1] / "data" / "deleted.json"


def _path(inventory_path: str) -> Path:
    p = Path(inventory_path)
    if not p.is_absolute():
        p = Path(__file__).resolve().parents[1] / p
    return p


def custom_devices() -> list[dict]:
    if not CUSTOM_PATH.exists():
        return []
    try:
        data = json.loads(CUSTOM_PATH.read_text("utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def deleted_ids() -> set:
    if not DELETED_PATH.exists():
        return set()
    try:
        data = json.loads(DELETED_PATH.read_text("utf-8"))
        return set(data) if isinstance(data, list) else set()
    except Exception:
        return set()


def hide(device_id: str) -> None:
    ids = deleted_ids()
    ids.add(device_id)
    DELETED_PATH.parent.mkdir(parents=True, exist_ok=True)
    DELETED_PATH.write_text(json.dumps(sorted(ids), ensure_ascii=False, indent=2), "utf-8")
    invalidate()


def unhide(device_id: str) -> None:
    ids = deleted_ids()
    if device_id in ids:
        ids.discard(device_id)
        DELETED_PATH.write_text(json.dumps(sorted(ids), ensure_ascii=False, indent=2), "utf-8")
        invalidate()


def yaml_path_for(inventory_path: str) -> Path:
    return _path(inventory_path)


def delete(device_id: str, inventory_path: str = "devices.yaml") -> bool:
    """真正删除设备：从 devices.yaml 移除、从自定义列表移除、清掉隐藏记录。"""
    removed = False

    # 1) devices.yaml
    try:
        path = _path(inventory_path)
        if path.exists():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            devices = data.get("devices") or []
            kept = [d for d in devices if str(d.get("id")) != device_id]
            if len(kept) != len(devices):
                data["devices"] = kept
                path.write_text(
                    yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
                    encoding="utf-8",
                )
                removed = True
    except Exception:  # noqa: BLE001
        pass

    # 2) 自定义设备
    try:
        items = custom_devices()
        kept = [d for d in items if str(d.get("id")) != device_id]
        if len(kept) != len(items):
            CUSTOM_PATH.parent.mkdir(parents=True, exist_ok=True)
            CUSTOM_PATH.write_text(
                json.dumps(kept, ensure_ascii=False, indent=2), "utf-8"
            )
            removed = True
    except Exception:  # noqa: BLE001
        pass

    # 3) 清掉历史隐藏记录
    try:
        ids = deleted_ids()
        if device_id in ids:
            ids.discard(device_id)
            DELETED_PATH.write_text(
                json.dumps(sorted(ids), ensure_ascii=False, indent=2), "utf-8"
            )
    except Exception:  # noqa: BLE001
        pass

    invalidate()
    return removed

def invalidate() -> None:
    global _CACHE
    _CACHE = None


def load_devices(inventory_path: str) -> list[dict]:
    """devices.yaml（内置，带模拟种子）+ data/devices.json（界面添加）合并。"""
    global _CACHE
    if _CACHE is not None:
        return _CACHE["devices"]

    path = _path(inventory_path)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    base = data.get("devices") or []

    merged: list[dict] = []
    index: dict[str, int] = {}
    for d in base:
        index[d["id"]] = len(merged)
        merged.append(dict(d, _source="yaml"))

    for d in custom_devices():
        did = d.get("id")
        if not did:
            continue
        if did in index:
            merged[index[did]] = dict(d, _source="custom")
        else:
            index[did] = len(merged)
            merged.append(dict(d, _source="custom"))

    hidden = deleted_ids()
    if hidden:
        merged = [d for d in merged if d.get("id") not in hidden]

    _CACHE = {"devices": merged}
    return merged


def get_device(inventory_path: str, device_id: str) -> dict | None:
    for d in load_devices(inventory_path):
        if d.get("id") == device_id:
            return d
    return None


def public_list(inventory_path: str) -> list[DeviceInfo]:
    out = []
    for d in load_devices(inventory_path):
        out.append(
            DeviceInfo(
                id=d["id"],
                name=d.get("name", d["id"]),
                vendor=d.get("vendor", "huawei"),
                driver=d.get("driver", "mock"),
                host=str(d.get("host", "")),
                port=int(d.get("port") or 22),
                site=d.get("site", ""),
                username=d.get("username", ""),
                device_type=d.get("device_type", ""),
                console=d.get("console") or {},
                links=d.get("links") or [],
                source=d.get("_source", "yaml"),
                editable=d.get("_source") == "custom",
            )
        )
    return out
