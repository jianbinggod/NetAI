import json

import httpx

from . import settings_store
from .config import settings
from .schemas import Plan, Step

CONFIRM_WORDS = {
    "y",
    "n",
    "yes",
    "no",
    "save",
    "write",
    "write memory",
    "copy run start",
}

SYSTEM_PROMPT = """你是资深网络工程师，负责把自然语言需求翻译成设备配置计划。

输出要求：只输出一个 JSON 对象，不要 markdown 代码块，不要任何解释文字。

JSON 结构：
{
  "intent": "一句话复述用户意图",
  "summary": "给工程师看的计划摘要",
  "risk": "low|medium|high",
  "steps": [{"title": "步骤名", "commands": ["命令1", "命令2"]}],
  "verify": ["验证命令"],
  "rollback": ["回滚命令"],
  "warnings": ["需要人工注意的点"]
}

规则：
1. 华为 VRP：进入配置视图用 system-view；进接口视图用 interface X；退回上一层用 quit；保存用 save。
2. 命令必须逐条、完整、可直接下发，不要带提示符、不要带注释、不要带行号。
3. 每条命令单独一个数组元素，禁止把多条命令合并成一个字符串。
4. 只做用户要求的事，不要顺手改无关配置。
5. 严禁生成 reboot、reset saved-configuration、format、delete /force 等破坏性命令。
6. 信息不足或需求不合理时，在 warnings 中说明，steps 给最小可行方案。
7. rollback 必须能撤销 steps 的影响，按相反顺序给出。
8. verify 使用 display 类命令。
9. 不要输出 save、y、n 等保存或交互确认命令，保存由执行器统一完成。
12. 只读需求（查看配置、查状态、看接口…）也必须把对应命令放进 steps，
    例如 "查看所有配置" → steps 里放 display current-configuration。
    禁止返回空 steps——空计划等于什么都没做。

11. 用户要求的配置与设备现状不同时，必须按用户要求覆盖，不能因为"已存在别的值"就跳过。
   例如用户要求给 Vlanif10 配 192.168.10.1，而当前是 192.168.0.1：
   计划里要先 undo ip address 再配新地址，并在 warnings 里说明发生了覆盖。
   只有在用户明确说"保持不变"时才可以跳过。

10. 先判断设备是交换机还是路由器：
   - 若配置里出现 interface Vlanif、型号为 AR 系列、或接口显示 Route Port，
     说明是路由器，其物理口默认三层，不要生成 port link-type / port default vlan /
     port trunk allow-pass / portswitch（多数 AR 版本不支持 portswitch）。
   - 路由器上用 interface Vlanif X + ip address 提供 VLAN 网关；
     需要 trunk 时用子接口 GigabitEthernet0/0/0.X + dot1q termination vid X。
   - 只有当设备确实是交换机（配置里有 port link-type 等二层命令）时，才生成二层端口命令。
"""


def sanitize_plan(plan: Plan) -> Plan:
    """剔除模型多输出的保存/交互确认命令，保存由执行器统一负责。"""
    steps = []
    for step in plan.steps:
        cmds = [c.strip() for c in step.commands if c and c.strip()]
        kept = [c for c in cmds if c.lower() not in CONFIRM_WORDS]
        if kept:
            steps.append(Step(title=step.title, commands=kept))
    plan.steps = steps
    plan.verify = [c for c in plan.verify if c and c.strip().lower() not in CONFIRM_WORDS]
    plan.rollback = [c for c in plan.rollback if c and c.strip().lower() not in CONFIRM_WORDS]
    return plan


def _extract_json(text: str) -> dict:
    """从模型输出中取出第一个到最后一个大括号之间的 JSON。"""
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("模型输出中找不到 JSON 对象")
    return json.loads(text[start : end + 1])


def _build_user_message(device: dict, config_text: str, instruction: str) -> str:
    cfg = config_text.strip()
    if len(cfg) > 4000:
        cfg = cfg[:4000] + "\n...(已截断)"
    return (
        "设备: " + device.get("name", device["id"])
        + " | id=" + device["id"]
        + " | 厂商=" + device.get("vendor", "huawei")
        + " | 站点=" + device.get("site", "-")
        + "\n\n当前配置:\n" + cfg
        + "\n\n用户需求: " + instruction.strip()
    )


async def make_plan(device: dict, config_text: str, instruction: str) -> tuple[Plan, str]:
    conf = settings_store.current()
    if not conf["llm_api_key"]:
        raise RuntimeError("未配置 API Key，请在右上角设置里填写")

    url = str(conf["llm_base_url"]).rstrip("/") + "/chat/completions"
    payload = {
        "model": conf["llm_model"],
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": _build_user_message(device, config_text, instruction)},
        ],
        "temperature": 0.1,
        "stream": False,
    }
    headers = {
        "Authorization": "Bearer " + str(conf["llm_api_key"]),
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(timeout=settings.llm_timeout) as client:
        resp = await client.post(url, json=payload, headers=headers)
        if resp.status_code >= 400:
            raise RuntimeError("模型接口 " + str(resp.status_code) + ": " + resp.text[:300])
        data = resp.json()

    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError) as exc:
        raise RuntimeError("模型返回结构异常") from exc

    obj = _extract_json(content)
    plan = Plan(**obj)
    plan.device_id = device["id"]
    if not plan.intent:
        plan.intent = instruction.strip()[:200]
    return plan, content
