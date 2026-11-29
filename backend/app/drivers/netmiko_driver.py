import asyncio

from .base import BaseDriver, DeviceError

ERROR_MARKERS = (
    "Error:",
    "% Invalid input",
    "% Unrecognized",
    "% Incomplete command",
    "% Ambiguous command",
    "Unrecognized command",
)


class NetmikoDriver(BaseDriver):
    """netmiko 驱动，支持 SSH 与 Telnet。"""

    transport = "ssh"

    def __init__(self, device: dict):
        super().__init__(device)
        self.conn = None

    def _device_type(self) -> str:
        dt = self.device.get("device_type")
        if not dt:
            dt = "huawei" if self.vendor == "huawei" else "cisco_ios"
        if self.transport == "telnet" and not dt.endswith("_telnet"):
            dt = dt + "_telnet"
        return dt

    def _port(self) -> int:
        if self.device.get("port"):
            return int(self.device["port"])
        return 23 if self.transport == "telnet" else 22

    async def connect(self) -> None:
        try:
            from netmiko import ConnectHandler
        except ImportError as exc:
            raise DeviceError("未安装 netmiko") from exc

        params = {
            "device_type": self._device_type(),
            "host": str(self.device["host"]),
            "port": self._port(),
            "username": self.device.get("username", ""),
            "password": self.device.get("password", ""),
            "timeout": int(self.device.get("timeout", 20)),
            "fast_cli": False,
        }
        self.conn = await asyncio.to_thread(ConnectHandler, **params)
        await self._prepare_session()

    async def _prepare_session(self) -> None:
        """关闭分屏，否则长输出会卡在 ---- More ----。"""
        if self.vendor in ("huawei", "ruijie", "hp"):
            try:
                await self.run("screen-length 0 temporary")
            except DeviceError:
                pass

    async def close(self) -> None:
        if self.conn is not None:
            try:
                await asyncio.to_thread(self.conn.disconnect)
            finally:
                self.conn = None

    async def run(self, command: str) -> str:
        if self.conn is None:
            raise DeviceError("设备未连接")
        out = await asyncio.to_thread(self.conn.send_command_timing, command, read_timeout=30)
        for marker in ERROR_MARKERS:
            if marker in out:
                raise DeviceError("设备返回错误: " + out.strip()[:300])
        return out
