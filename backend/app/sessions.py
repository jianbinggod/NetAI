import asyncio
import time

from .drivers import get_driver


class DeviceSession:
    """一台设备的一条持久 CLI 会话（等价于打开一个终端窗口）。"""

    def __init__(self, device: dict):
        self.device = device
        self.driver = None
        self.last_used = 0.0
        self.lock = asyncio.Lock()

    async def ensure(self):
        if self.driver is None:
            drv = get_driver(self.device)
            await drv.connect()
            self.driver = drv
        self.last_used = time.time()
        return self.driver

    async def close(self) -> None:
        if self.driver is not None:
            try:
                await self.driver.close()
            finally:
                self.driver = None

    @property
    def connected(self) -> bool:
        return self.driver is not None


class SessionManager:
    def __init__(self) -> None:
        self._sessions: dict[str, DeviceSession] = {}

    def get(self, device: dict) -> DeviceSession:
        key = device["id"]
        if key not in self._sessions:
            self._sessions[key] = DeviceSession(device)
        return self._sessions[key]

    def status(self) -> dict[str, bool]:
        return {k: v.connected for k, v in self._sessions.items()}

    async def exec(self, device: dict, command: str) -> tuple[bool, str]:
        session = self.get(device)
        async with session.lock:
            try:
                drv = await session.ensure()
                out = await drv.run(command)
                return True, out
            except Exception as exc:  # noqa: BLE001
                return False, str(exc)

    async def connect(self, device: dict) -> tuple[bool, str]:
        session = self.get(device)
        async with session.lock:
            try:
                await session.ensure()
                return True, "已连接"
            except Exception as exc:  # noqa: BLE001
                return False, str(exc)

    async def disconnect(self, device_id: str) -> bool:
        session = self._sessions.get(device_id)
        if not session:
            return False
        await session.close()
        return True


manager = SessionManager()
