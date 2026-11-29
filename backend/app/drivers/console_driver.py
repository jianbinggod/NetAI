import serial

from .terminal import TerminalDriver


class ConsoleDriver(TerminalDriver):
    """串口 / 终端服务器接入。

    devices.yaml：

      driver: console
      console:
        transport: tcp        # 终端服务器(ser2net/socat)，或 serial 走本机串口
        host: 192.168.116.128
        port: 4001

      driver: console
      console:
        transport: serial
        device: /dev/ttyUSB0
        baud: 9600
    """

    def __init__(self, device: dict):
        super().__init__(device)
        self.cfg = device.get("console") or {}

    def _url(self) -> str:
        if self.cfg.get("transport", "tcp") == "serial":
            return str(self.cfg.get("device", "/dev/ttyUSB0"))
        return "socket://" + str(self.cfg.get("host")) + ":" + str(self.cfg.get("port", 4001))

    def _open(self) -> None:
        self.io = serial.serial_for_url(
            self._url(),
            baudrate=int(self.cfg.get("baud", 9600)),
            timeout=0.2,
        )

    def _close(self) -> None:
        self.io.close()

    def _read_some(self) -> str:
        data = self.io.read(4096) or b""
        return data.decode(self.encoding, "replace")

    def _send(self, text: str) -> None:
        self.io.write(text.encode(self.encoding, "replace"))
        self.io.flush()
