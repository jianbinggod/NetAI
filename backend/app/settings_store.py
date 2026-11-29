import json
import time
from pathlib import Path

from .config import settings as env

STORE_PATH = Path(__file__).resolve().parents[1] / "data" / "settings.json"

PRESETS = [
    {
        "id": "deepseek",
        "name": "DeepSeek 官方",
        "base_url": "https://api.deepseek.com",
        "models": ["deepseek-chat", "deepseek-reasoner"],
    },
    {
        "id": "ark",
        "name": "火山引擎方舟",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "models": ["deepseek-v3-250324", "deepseek-r1-250528"],
    },
    {
        "id": "moonshot",
        "name": "Moonshot",
        "base_url": "https://api.moonshot.cn/v1",
        "models": ["moonshot-v1-8k"],
    },
    {
        "id": "custom",
        "name": "自定义（OpenAI 兼容）",
        "base_url": "",
        "models": [],
    },
]

_DEFAULTS = {
    "llm_base_url": env.llm_base_url,
    "llm_model": env.llm_model,
    "llm_api_key": env.llm_api_key,
    "ui_progress": True,
    "ui_compact": False,
    "ai_review": True,
}

_KEYS = ("llm_base_url", "llm_model", "llm_api_key", "ui_progress", "ui_compact", "ai_review")

_cache: dict | None = None


def _load() -> dict:
    global _cache
    if _cache is not None:
        return _cache
    data = dict(_DEFAULTS)
    if STORE_PATH.exists():
        try:
            data.update(json.loads(STORE_PATH.read_text("utf-8")))
        except Exception:
            pass
    _cache = data
    return _cache


def current() -> dict:
    return dict(_load())


def save(patch: dict) -> dict:
    global _cache
    data = _load()
    for k in _KEYS:
        if k in patch and patch[k] is not None:
            data[k] = patch[k]
    _cache = data
    STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STORE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    return dict(data)


def mask(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return key[:4] + "*" * (len(key) - 8) + key[-4:]


def public() -> dict:
    d = _load()
    return {
        "llm": {
            "base_url": d["llm_base_url"],
            "model": d["llm_model"],
            "key_set": bool(d["llm_api_key"]),
            "key_masked": mask(d["llm_api_key"]),
        },
        "ui": {
            "progress": bool(d["ui_progress"]),
            "compact": bool(d["ui_compact"]),
            "review": bool(d["ai_review"]),
        },
        "presets": PRESETS,
    }


async def test_connection() -> dict:
    import httpx

    d = _load()
    if not d["llm_api_key"]:
        return {"ok": False, "message": "未填写 API Key", "latency_ms": 0}
    if not d["llm_base_url"]:
        return {"ok": False, "message": "未填写 Base URL", "latency_ms": 0}

    url = str(d["llm_base_url"]).rstrip("/") + "/chat/completions"
    payload = {
        "model": d["llm_model"],
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 8,
    }
    t0 = time.time()
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                url,
                json=payload,
                headers={"Authorization": "Bearer " + str(d["llm_api_key"])},
            )
        ms = int((time.time() - t0) * 1000)
        if resp.status_code >= 400:
            return {"ok": False, "message": str(resp.status_code) + ": " + resp.text[:200], "latency_ms": ms}
        data = resp.json()
        real = (data.get("model") or d["llm_model"])
        return {"ok": True, "message": "连接正常，实际模型 " + str(real), "latency_ms": ms}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": str(exc)[:200], "latency_ms": int((time.time() - t0) * 1000)}
