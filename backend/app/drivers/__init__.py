from .base import BaseDriver, DeviceError
from .console_driver import ConsoleDriver
from .mock import MockDriver
from .netmiko_driver import NetmikoDriver
from .telnet_driver import TelnetDriver

DRIVERS = {
    "mock": MockDriver,
    "netmiko": NetmikoDriver,
    "ssh": NetmikoDriver,
    "telnet": TelnetDriver,
    "console": ConsoleDriver,
}


def get_driver(device: dict) -> BaseDriver:
    kind = str(device.get("driver") or "mock").lower()
    cls = DRIVERS.get(kind, MockDriver)
    return cls(device)
