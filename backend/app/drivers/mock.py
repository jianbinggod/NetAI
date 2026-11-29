import asyncio
import json
import re
from pathlib import Path

from .base import BaseDriver, DeviceError

STATE_DIR = Path(__file__).resolve().parents[2] / "state"
_LOCK = asyncio.Lock()

IFACE_ONLY = ("port ", "ip address", "description ", "shutdown", "undo shutdown", "undo port")


class MockDriver(BaseDriver):
    """文件持久化的华为 VRP 模拟器，用于无真机时跑通全流程。

    视图：user -> system -> (vlan | interface)
    """

    def __init__(self, device: dict):
        super().__init__(device)
        self.state_file = STATE_DIR / (device["id"] + ".json")
        self.state: dict = {}
        self.mode = "user"
        self.current_if: str | None = None
        self.current_vlan: str | None = None

    # ---------- 状态 ----------
    def _seed(self) -> dict:
        seed = self.device.get("seed") or {}
        hostname = seed.get("hostname") or self.device["id"].upper()
        vlans = {}
        for v in seed.get("vlans") or [1]:
            vlans[str(v)] = "VLAN " + str(v).zfill(4)
        ifaces = {}
        for item in seed.get("interfaces") or []:
            ifaces[item["name"]] = {
                "link_type": item.get("link_type", "access"),
                "vlan": item.get("vlan"),
                "allow": list(item.get("allow") or []),
                "ip": item.get("ip"),
                "desc": item.get("desc", ""),
                "admin_up": True,
            }
        return {
            "hostname": hostname,
            "vlans": vlans,
            "vlan_desc": {},
            "interfaces": ifaces,
            "routes": list(seed.get("routes") or []),
            "extra": [],
        }

    async def connect(self) -> None:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        if self.state_file.exists():
            self.state = json.loads(self.state_file.read_text("utf-8"))
        else:
            self.state = self._seed()
            self._persist()
        self.state.setdefault("vlan_desc", {})
        self.mode = "user"
        self.current_if = None
        self.current_vlan = None

    async def close(self) -> None:
        self._persist()

    def _persist(self) -> None:
        self.state_file.write_text(
            json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # ---------- 执行 ----------
    async def run(self, command: str) -> str:
        cmd = command.strip()
        if not cmd:
            return ""
        async with _LOCK:
            try:
                if self.vendor == "cisco":
                    return self._run_cisco(cmd)
                return self._run_huawei(cmd)
            finally:
                self._persist()

    def _fail(self, cmd: str) -> None:
        raise DeviceError(
            "Error: Unrecognized command found at '^' position. (命令: " + cmd + ")"
        )

    def _run_huawei(self, cmd: str) -> str:
        low = cmd.lower()

        if low in ("system-view", "sys"):
            if self.mode != "user":
                raise DeviceError("Error: Already in the system view.")
            self.mode = "system"
            return ""

        if low == "quit":
            if self.mode == "interface":
                self.current_if = None
                self.mode = "system"
            elif self.mode == "vlan":
                self.current_vlan = None
                self.mode = "system"
            elif self.mode == "system":
                self.mode = "user"
            return ""

        if low == "return":
            self.mode = "user"
            self.current_if = None
            self.current_vlan = None
            return ""

        if low.startswith("screen-length") or low.startswith("screen-width"):
            return ""

        if low == "save" or low.startswith("save "):
            return (
                "The current configuration will be written to the device.\n"
                "Are you sure to continue? (y/n)[n]:y\n"
                "Now saving the current configuration to the slot 0.\n"
                "Save the configuration successfully."
            )

        if low.startswith("display") or low.startswith("show "):
            return self._display(cmd)

        if self.mode == "user":
            self._fail(cmd)

        if self.mode == "vlan":
            m = re.match(r"^description\s+(.+)$", cmd, re.I)
            if m and self.current_vlan:
                self.state["vlan_desc"][self.current_vlan] = m.group(1).strip()
                return ""
            self._fail(cmd)

        if self.mode == "interface":
            return self._iface_cmd(cmd)

        return self._system_cmd(cmd)

    def _system_cmd(self, cmd: str) -> str:
        low = cmd.lower()

        if low.startswith(IFACE_ONLY):
            raise DeviceError("Error: 该命令需在接口视图下执行，请先 interface X。")

        m = re.match(r"^sysname\s+(\S+)$", cmd, re.I)
        if m:
            self.state["hostname"] = m.group(1)
            return ""

        m = re.match(r"^vlan\s+batch\s+(.+)$", cmd, re.I)
        if m:
            for tok in m.group(1).split():
                if tok.isdigit():
                    self.state["vlans"][tok] = "VLAN " + tok.zfill(4)
            return ""

        m = re.match(r"^vlan\s+(\d+)$", cmd, re.I)
        if m:
            v = m.group(1)
            self.state["vlans"][v] = "VLAN " + v.zfill(4)
            self.mode = "vlan"
            self.current_vlan = v
            return ""

        m = re.match(r"^undo\s+vlan\s+(\d+)$", cmd, re.I)
        if m:
            self.state["vlans"].pop(m.group(1), None)
            self.state["vlan_desc"].pop(m.group(1), None)
            return ""

        m = re.match(r"^interface\s+(\S+)$", cmd, re.I)
        if m:
            name = m.group(1)
            self.state["interfaces"].setdefault(
                name,
                {
                    "link_type": "access",
                    "vlan": None,
                    "allow": [],
                    "ip": None,
                    "desc": "",
                    "admin_up": True,
                },
            )
            self.current_if = name
            self.mode = "interface"
            return ""

        m = re.match(r"^(undo\s+)?ip\s+route-static\s+(\S+)\s+(\S+)\s+(\S+)$", cmd, re.I)
        if m:
            undo, dst, mask, nh = m.groups()
            line = "ip route-static " + dst + " " + mask + " " + nh
            if undo:
                if line in self.state["routes"]:
                    self.state["routes"].remove(line)
            elif line not in self.state["routes"]:
                self.state["routes"].append(line)
            return ""

        if cmd not in self.state["extra"]:
            self.state["extra"].append(cmd)
        return ""

    def _iface_cmd(self, cmd: str) -> str:
        low = cmd.lower()
        iface = self.state["interfaces"][self.current_if]

        m = re.match(r"^port\s+link-type\s+(access|trunk|hybrid)$", cmd, re.I)
        if m:
            iface["link_type"] = m.group(1).lower()
            return ""

        if re.match(r"^undo\s+port\s+link-type", cmd, re.I):
            iface["link_type"] = "access"
            return ""

        m = re.match(r"^port\s+default\s+vlan\s+(\d+)$", cmd, re.I)
        if m:
            v = m.group(1)
            iface["vlan"] = int(v)
            self.state["vlans"].setdefault(v, "VLAN " + v.zfill(4))
            return ""
        if re.match(r"^undo\s+port\s+default\s+vlan", cmd, re.I):
            iface["vlan"] = None
            return ""

        m = re.match(r"^port\s+trunk\s+allow-pass\s+vlan\s+(.+)$", cmd, re.I)
        if m:
            # 真机语义：把 VLAN 追加到放行列表，不是覆盖
            if iface.get("link_type") != "trunk":
                raise DeviceError(
                    "Error: The port is not in trunk mode. "
                    "请先执行 port link-type trunk。"
                )
            arg = m.group(1).strip()
            if arg.lower() == "all":
                iface["allow"] = ["all"]
            else:
                vlans = []
                for tok in arg.replace(" to ", "-").split():
                    if "-" in tok:
                        parts = tok.split("-")
                        try:
                            vlans.extend(str(i) for i in range(int(parts[0]), int(parts[1]) + 1))
                        except (ValueError, IndexError):
                            pass
                    elif tok.isdigit():
                        vlans.append(tok)
                current = [v for v in iface.get("allow") or [] if v != "all"]
                merged = current + [v for v in vlans if v not in current]
                iface["allow"] = sorted(merged, key=lambda x: int(x)) if merged else []
                for v in vlans:
                    self.state["vlans"].setdefault(v, "VLAN " + v.zfill(4))
            return ""
        m = re.match(r"^undo\s+port\s+trunk\s+allow-pass\s+vlan\s+(.+)$", cmd, re.I)
        if m:
            drop = {t for t in m.group(1).split() if t.isdigit()}
            iface["allow"] = [v for v in (iface.get("allow") or []) if v not in drop]
            return ""
        if re.match(r"^undo\s+port\s+trunk\s+allow-pass", cmd, re.I):
            iface["allow"] = []
            return ""

        m = re.match(r"^ip\s+address\s+(\S+)(?:\s+(\S+))?$", cmd, re.I)
        if m:
            addr = m.group(1)
            mask = m.group(2)
            iface["ip"] = addr + (" " + mask if mask else "")
            return ""

        m = re.match(r"^description\s+(.+)$", cmd, re.I)
        if m:
            iface["desc"] = m.group(1).strip()
            return ""
        if low.startswith("undo description"):
            iface["desc"] = ""
            return ""

        if low == "shutdown":
            iface["admin_up"] = False
            return ""
        if low == "undo shutdown":
            iface["admin_up"] = True
            return ""

        if cmd not in self.state["extra"]:
            self.state["extra"].append(cmd)
        return ""

    def _run_cisco(self, cmd: str) -> str:
        low = cmd.lower()
        if low in ("configure terminal", "conf t"):
            self.mode = "system"
            return "Enter configuration commands, one per line. End with CNTL/Z."
        if low in ("end", "exit"):
            self.mode = "user"
            self.current_if = None
            return ""
        if low.startswith("show "):
            return self._display(cmd)
        if low.startswith("write memory") or low == "copy run start":
            return "Building configuration...\n[OK]"
        if self.mode == "user":
            raise DeviceError("% Invalid input detected at '^' marker. (命令: " + cmd + ")")
        m = re.match(r"^hostname\s+(\S+)$", cmd, re.I)
        if m:
            self.state["hostname"] = m.group(1)
            return ""
        m = re.match(r"^interface\s+(\S+)$", cmd, re.I)
        if m:
            name = m.group(1)
            self.state["interfaces"].setdefault(
                name,
                {
                    "link_type": "access",
                    "vlan": None,
                    "allow": [],
                    "ip": None,
                    "desc": "",
                    "admin_up": True,
                },
            )
            self.current_if = name
            self.mode = "interface"
            return ""
        if cmd not in self.state["extra"]:
            self.state["extra"].append(cmd)
        return ""

    # ---------- 显示 ----------
    def _display(self, cmd: str) -> str:
        low = cmd.lower()
        if "current-configuration" in low or low.startswith("show running-config"):
            return self._render_config()
        if low.startswith("display vlan") or low.startswith("show vlan"):
            return self._render_vlans()
        if "interface brief" in low or "ip interface brief" in low:
            return self._render_ifaces()
        if "routing-table" in low or low.startswith("show ip route"):
            return self._render_routes()
        if low.startswith("display version") or low.startswith("show version"):
            return (
                "Huawei Versatile Routing Platform Software\n"
                "VRP (R) software, Version 8.180\n"
                "Copyright (C) 2012-2024 Huawei Technologies Co., Ltd."
            )
        if low.startswith("display this"):
            return self._render_iface_block(self.current_if) if self.current_if else ""
        return ""

    def _render_config(self) -> str:
        s = self.state
        lines = ["#", "sysname " + s["hostname"], "#"]
        vids = sorted(s["vlans"].keys(), key=lambda x: int(x))
        if vids:
            lines.append("vlan batch " + " ".join(vids))
            lines.append("#")
        for name in sorted(s["interfaces"].keys()):
            block = self._render_iface_block(name)
            if block:
                lines.extend(block.rstrip("\n").split("\n"))
                lines.append("#")
        for r in s["routes"]:
            lines.append(r)
        if s["routes"]:
            lines.append("#")
        for e in s["extra"]:
            lines.append(e)
        lines.append("return")
        return "\n".join(lines)

    def _render_iface_block(self, name: str | None) -> str:
        if not name:
            return ""
        i = self.state["interfaces"][name]
        out = ["interface " + name]
        if i.get("desc"):
            out.append(" description " + i["desc"])
        if i.get("ip"):
            out.append(" ip address " + i["ip"])
        if i.get("link_type"):
            out.append(" port link-type " + i["link_type"])
        if i.get("vlan"):
            out.append(" port default vlan " + str(i["vlan"]))
        if i.get("allow"):
            out.append(" port trunk allow-pass vlan " + " ".join(str(v) for v in i["allow"]))
        if not i.get("admin_up", True):
            out.append(" shutdown")
        return "\n".join(out) + "\n"

    def _render_vlans(self) -> str:
        vids = sorted(self.state["vlans"].keys(), key=lambda x: int(x))
        head = [
            "The total number of vlans is : " + str(len(vids)),
            "-" * 70,
            "",
            "VID  Status  Property      MAC-LRN Statistics Description",
            "-" * 70,
        ]
        rows = []
        for v in vids:
            rows.append(
                v.ljust(4)
                + " enable  default       enable  disable    "
                + "VLAN "
                + v.zfill(4)
            )
        return "\n".join(head + rows)

    def _render_ifaces(self) -> str:
        head = [
            "Interface                   PHY      Protocol  InUti OutUti   inErrors  outErrors",
        ]
        rows = []
        for name in sorted(self.state["interfaces"].keys()):
            i = self.state["interfaces"][name]
            phy = "up" if i.get("admin_up", True) else "*down"
            rows.append(
                name.ljust(28)
                + phy.ljust(9)
                + "up".ljust(10)
                + "0%".ljust(7)
                + "0%".ljust(9)
                + "0".ljust(11)
                + "0"
            )
        return "\n".join(head + rows)

    def _render_routes(self) -> str:
        head = [
            "Route Flags: R - relay, D - download to fib",
            "-" * 70,
            "Routing Tables: Public",
            "Destination/Mask    Proto   Pre  Cost      Flags NextHop         Interface",
        ]
        rows = []
        for r in self.state["routes"]:
            parts = r.split()
            if len(parts) >= 5:
                dst, mask, nh = parts[2], parts[3], parts[4]
                rows.append(
                    dst.ljust(20)
                    + "Static  60   0         RD   "
                    + nh.ljust(16)
                    + "GigabitEthernet0/0/0"
                )
        return "\n".join(head + rows)
