import telnetlib

from .terminal import TerminalDriver


class TelnetDriver(TerminalDriver):
    """Telnet 接入。明文传输，仅建议隔离实验网使用。"""

    transport = "telnet"

    def __init__(self, device: dict):
        super().__init__(device)
        self._conn = None

    def _open(self) -> None:
        self._conn = telnetlib.Telnet(
            str(self.device["host"]),
            int(self.device.get("port") or 23),
            timeout=float(self.device.get("timeout", 10)),
        )
        self.io = self._conn

    def _close(self) -> None:
        self._conn.close()

    def _read_some(self) -> str:
        try:
            data = self._conn.read_very_eager()
        except EOFError:
            return ""
        return data.decode(self.encoding, "replace")

    def _send(self, text: str) -> None:
        self._conn.write(text.encode(self.encoding, "replace"))
