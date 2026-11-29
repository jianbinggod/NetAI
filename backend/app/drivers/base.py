class DeviceError(Exception):
    """设备返回错误或连接失败。"""


class BaseDriver:
    vendor = "huawei"

    def __init__(self, device: dict):
        self.device = device
        self.vendor = device.get("vendor", "huawei")

    async def connect(self) -> None:
        raise NotImplementedError

    async def close(self) -> None:
        raise NotImplementedError

    async def run(self, command: str) -> str:
        raise NotImplementedError

    async def snapshot(self) -> str:
        cmd = "show running-config" if self.vendor == "cisco" else "display current-configuration"
        return await self.run(cmd)

    async def save(self) -> str:
        cmd = "write memory" if self.vendor == "cisco" else "save"
        return await self.run(cmd)
