import asyncio
import re
import time

from .base import BaseDriver, DeviceError

PROMPT_LINE_RE = re.compile(r"^\s*[<\[][^\]>\r\n]{1,80}[>\]]\s*$")
END_PROMPT_RE = re.compile(r"[<\[][^\]>\r\n]{1,80}[>\]]\s*$")
ERROR_MARKERS = ("Error:", "% Invalid input", "% Unrecognized", "Unrecognized command")
MORE_MARKERS = ("---- More ----", "--More--", "<--- More --->")


class TerminalDriver(BaseDriver):
    """裸终端会话基类：Console(串口/终端服务器) 与 Telnet 共用。

    子类只需实现 _open / _close / _read_some / _send 四个动作。
    """

    def __init__(self, device: dict):
        super().__init__(device)
        self.io = None
        self.encoding = str(device.get("encoding", "utf-8"))

    # ---------- 子类实现 ----------
    def _open(self) -> None:
        raise NotImplementedError

    def _close(self) -> None:
        raise NotImplementedError

    def _read_some(self) -> str:
        raise NotImplementedError

    def _send(self, text: str) -> None:
        raise NotImplementedError

    # ---------- 会话 ----------
    async def connect(self) -> None:
        await asyncio.to_thread(self._open)
        await asyncio.sleep(0.3)
        text = await self._collect(3.0)
        if re.search(r"[Uu]sername|[Ll]ogin\s*:", text):
            self._send(str(self.device.get("username") or "") + "\r\n")
            text = await self._collect(3.0)
        if re.search(r"[Pp]assword", text):
            self._send(str(self.device.get("password") or "") + "\r\n")
            text = await self._collect(3.0)
        # 首屏可能已经带回提示符，别再等第二个
        if END_PROMPT_RE.search(text.rstrip()):
            return
        await self._read_until_prompt(timeout=8.0)

    async def close(self) -> None:
        if self.io is not None:
            try:
                await asyncio.to_thread(self._close)
            finally:
                self.io = None

    async def _collect(self, timeout: float) -> str:
        deadline = time.monotonic() + timeout
        buf = ""
        while time.monotonic() < deadline:
            chunk = await asyncio.to_thread(self._read_some)
            if chunk:
                buf += chunk
            else:
                await asyncio.sleep(0.05)
        return buf

    async def _read_until_prompt(self, timeout: float = 12.0) -> str:
        deadline = time.monotonic() + timeout
        buf = ""
        while time.monotonic() < deadline:
            chunk = await asyncio.to_thread(self._read_some)
            if chunk:
                buf += chunk
                for marker in MORE_MARKERS:
                    if marker in buf:
                        self._send(" ")
                        buf = buf.replace(marker, "")
                        deadline = time.monotonic() + timeout
                        break
                if END_PROMPT_RE.search(buf.rstrip()):
                    return buf
            else:
                await asyncio.sleep(0.05)
        raise DeviceError("等待提示符超时，最后收到: " + repr(buf[-200:]))

    @staticmethod
    def _strip(text: str, command: str) -> str:
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        out = []
        for line in lines:
            if command and line.strip() == command.strip():
                continue
            out.append(line)
        while out and not out[-1].strip():
            out.pop()
        if out and PROMPT_LINE_RE.match(out[-1]):
            out.pop()
        while out and not out[0].strip():
            out.pop(0)
        return "\n".join(out).strip()

    async def run(self, command: str) -> str:
        if self.io is None:
            raise DeviceError("设备未连接")
        self._send(command + "\r\n")
        raw = await self._read_until_prompt()
        text = self._strip(raw, command)
        for marker in ERROR_MARKERS:
            if marker in text:
                raise DeviceError("设备返回错误: " + text[:300])
        return text

    async def snapshot(self) -> str:
        return await self.run("show running-config" if self.vendor == "cisco" else "display current-configuration")

    async def save(self) -> str:
        return await self.run("write memory" if self.vendor == "cisco" else "save")
