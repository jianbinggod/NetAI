from typing import Literal

from pydantic import BaseModel, Field


class DeviceInfo(BaseModel):
    id: str
    name: str
    vendor: str
    driver: str
    host: str
    port: int = 22
    site: str = ""
    username: str = ""
    device_type: str = ""
    console: dict = Field(default_factory=dict)
    links: list[dict] = Field(default_factory=list)
    source: str = "yaml"
    editable: bool = False


class Step(BaseModel):
    title: str = ""
    commands: list[str] = Field(default_factory=list)


class Plan(BaseModel):
    device_id: str = ""
    intent: str = ""
    summary: str = ""
    risk: Literal["low", "medium", "high"] = "low"
    steps: list[Step] = Field(default_factory=list)
    verify: list[str] = Field(default_factory=list)
    rollback: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    def all_commands(self) -> list[str]:
        out: list[str] = []
        for step in self.steps:
            out.extend(step.commands)
        return out


class Finding(BaseModel):
    level: Literal["deny", "warn", "info"]
    command: str
    reason: str


class PlanResponse(BaseModel):
    plan: Plan
    findings: list[Finding] = Field(default_factory=list)
    blocked: bool = False
    raw_model_output: str = ""


class PlanRequest(BaseModel):
    device_id: str
    instruction: str
    # 本地代理模式下由前端传入设备配置，后端不再自己去连设备
    config: str | None = None


class ExecuteRequest(BaseModel):
    device_id: str
    plan: Plan
    dry_run: bool = True
    run_id: str = ""


class DevicePlan(BaseModel):
    device_id: str
    summary: str = ""
    steps: list[Step] = Field(default_factory=list)
    verify: list[str] = Field(default_factory=list)
    rollback: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class MultiPlan(BaseModel):
    intent: str = ""
    summary: str = ""
    risk: Literal["low", "medium", "high"] = "low"
    order: list[str] = Field(default_factory=list)
    plans: list[DevicePlan] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    def by_device(self) -> dict[str, DevicePlan]:
        return {p.device_id: p for p in self.plans}


class MultiPlanRequest(BaseModel):
    device_ids: list[str]
    instruction: str
    configs: dict[str, str] | None = None


class ExecuteMultiRequest(BaseModel):
    devices: list[str]
    plan: MultiPlan
    dry_run: bool = True
    run_id: str = ""
