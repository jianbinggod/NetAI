import httpx
from pydantic import BaseModel

from . import settings_store
from .planner import _extract_json
from .schemas import Plan

SYSTEM_PROMPT = """你是资深网络工程师，负责在配置下发前审查一份变更计划。

你会拿到：设备当前配置、即将逐条下发的命令。
请找出**真实存在**的问题，并给出可执行的优化建议。

只输出一个 JSON 对象，不要 markdown，不要解释：
{
  "risk": "low|medium|high",
  "problems": [
    {
      "command": "出问题的命令",
      "reason": "为什么有问题",
      "effect": "会导致什么（设备拒绝/业务中断/配置冲突）",
      "severity": "block|warn",
      "remedy": "怎么解决（可给命令）"
    }
  ],
  "suggestions": [
    {"title": "简短标题", "detail": "具体怎么做"}
  ]
}

判断标准：
1. severity=block 表示这条命令必然失败或会中断业务；warn 表示有风险但能执行。
2. 必须结合设备当前配置判断，不要凭空推测。
3. 重点是：地址/掩码冲突、接口已有配置被覆盖、命令顺序不对、缺少必要的前置命令、
   会让管理面失联的操作、遗漏的验证步骤。
4. suggestions 给真正有用的：命令可合并、顺序可优化、缺少验证、影响面提示。
5. 最多 6 条 problems、5 条 suggestions；没问题就返回空数组，不要硬凑。
6. 如果给了用户原始需求，要检查计划是否完整覆盖了它：
   用户要求改的每一项都必须出现在计划里；漏掉的写进 problems，severity=block。
"""


class ReviewRequest(BaseModel):
    device_id: str
    config: str = ""
    plan: Plan
    instruction: str = ""


def _plan_text(plan: Plan) -> str:
    lines = []
    for i, step in enumerate(plan.steps):
        lines.append(str(i + 1) + ". " + (step.title or ""))
        for c in step.commands:
            lines.append("   $ " + c)
    return "\n".join(lines)


async def review_plan(device: dict, config: str, plan: Plan, instruction: str = "") -> dict:
    conf = settings_store.current()
    if not conf["llm_api_key"]:
        raise RuntimeError("未配置 API Key")

    cfg = config.strip()
    if len(cfg) > 3500:
        cfg = cfg[:3500] + "\n...(已截断)"

    user_msg = (
        "设备: " + device.get("name", device["id"])
        + " | 厂商: " + device.get("vendor", "huawei")
        + ("\n\n用户原始需求: " + instruction.strip() if instruction.strip() else "")
        + "\n\n当前配置:\n" + cfg
        + "\n\n即将执行的计划:\n" + _plan_text(plan)
    )

    url = str(conf["llm_base_url"]).rstrip("/") + "/chat/completions"
    payload = {
        "model": conf["llm_model"],
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
        "temperature": 0.2,
        "stream": False,
    }
    headers = {
        "Authorization": "Bearer " + str(conf["llm_api_key"]),
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(url, json=payload, headers=headers)
        if resp.status_code >= 400:
            raise RuntimeError("模型接口 " + str(resp.status_code) + ": " + resp.text[:200])
        data = resp.json()

    obj = _extract_json(data["choices"][0]["message"]["content"])
    obj.setdefault("risk", "low")
    obj.setdefault("problems", [])
    obj.setdefault("suggestions", [])
    return obj
