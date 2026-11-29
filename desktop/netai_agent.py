#!/usr/bin/env python3
"""NetAI 本地代理

在用户自己的电脑上运行，负责用 SSH / Telnet / Console 连接网络设备，
网页通过 http://127.0.0.1:8787 调用它。后端只负责 LLM 规划。

用法：
    pip install netmiko pyserial
    python netai_agent.py --port 8787

接口：
    GET  /health
    POST /connect   {driver, host, port, username, password, device_type, vendor, console}
    POST /exec      {session, command}
    POST /snapshot  {session}
    POST /close     {session}
    GET  /sessions
"""
import argparse
import json
import re
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "1.0.0"
PROMPT_LINE = re.compile(r"^\s*[<\[][^\]>\r\n]{1,80}[>\]]\s*$")
END_PROMPT = re.compile(r"[<\[][^\]>\r\n]{1,80}[>\]]\s*$")
ERROR_MARKERS = ("Error:", "% Invalid input", "% Unrecognized", "Unrecognized command")
MORE_MARKERS = ("---- More ----", "--More--", "<--- More --->")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
PARTIAL_ANSI_RE = re.compile(r"\[\d{1,3}[A-Z]")

SESSIONS = {}
SESSION_KEY = {}
LOCK = threading.Lock()


# ------------------------------------------------------------------ 会话实现
def strip_trailing_logs(text):
    """剥掉结尾的设备异步日志行（% Interface ... UP、时间戳开头等）。

    设备配置生效时会推日志，日志插在提示符后面，导致「结尾是提示符」
    的判断失败，读命令就超时。
    """
    newline = chr(10)
    lines = text.replace(chr(13) + newline, newline).replace(chr(13), newline).split(newline)
    while lines:
        last = lines[-1].strip()
        if not last:
            lines.pop()
            continue
        if last.startswith(("%", "*")) or "%%" in last:
            lines.pop()
            continue
        if re.match(r"^[A-Z][a-z]{2}\s+\d{1,2}\s+\d{4}\s", last):
            lines.pop()
            continue
        break
    return newline.join(lines)


def ends_with_prompt(text):
    """判断输出（允许尾部有设备日志）是否已经回到提示符。"""
    clean = PARTIAL_ANSI_RE.sub("", ANSI_RE.sub("", str(text)))
    return bool(END_PROMPT.search(strip_trailing_logs(clean).rstrip()))


def extract_prompt(text):
    """从设备输出里取最后一行的提示符。"""
    clean = PARTIAL_ANSI_RE.sub("", ANSI_RE.sub("", str(text)))
    for line in reversed(clean.replace("\r\n", "\n").split("\n")):
        if END_PROMPT.search(line.strip()):
            return line.strip()
    return ""


class BaseSession:
    def __init__(self, cfg):
        self.cfg = cfg
        self.vendor = str(cfg.get("vendor") or "huawei").lower()
        self.encoding = str(cfg.get("encoding") or "utf-8")
        self.last_prompt = ""
        self.more = False
        self.busy = False

    def prompt(self):
        return self.last_prompt

    def write_raw(self, text):
        pass

    def save(self):
        return self.run("save")

    def send_break(self, seq="\x03"):
        """只写控制字符，不读——由正在执行的那条命令自己收尾。"""
        self.write_raw(seq)

    def interrupt(self, seq="\x03"):
        return ""

    def run(self, command):
        raise NotImplementedError

    def snapshot(self):
        return self.run(
            "show running-config" if self.vendor == "cisco" else "display current-configuration"
        )

    def close(self):
        pass


class SshSession(BaseSession):
    def __init__(self, cfg):
        super().__init__(cfg)
        try:
            from netmiko import ConnectHandler
        except ImportError:
            raise RuntimeError("本地未安装 netmiko，请执行 pip install netmiko")
        dt = cfg.get("device_type") or ("huawei" if self.vendor == "huawei" else "cisco_ios")
        self.conn = ConnectHandler(
            device_type=dt,
            host=str(cfg["host"]),
            port=int(cfg.get("port") or 22),
            username=cfg.get("username") or "",
            password=cfg.get("password") or "",
            timeout=int(cfg.get("timeout") or 20),
            fast_cli=False,
        )
        if self.vendor in ("huawei", "ruijie", "hp"):
            try:
                self.conn.send_command_timing("screen-length 0 temporary", read_timeout=10)
            except Exception:
                pass
        try:
            self.last_prompt = self.conn.find_prompt()
        except Exception:
            self.last_prompt = ""

    def run(self, command, page=False):
        self.busy = True
        try:
            try:
                self.conn.clear_buffer()
            except Exception:
                pass
            stripped = str(command or "").strip().lower()
            # system-view 幂等：已经在系统视图里再发会报 Unrecognized command
            if stripped == "system-view" and str(self.last_prompt or "").startswith("["):
                return "Enter system view, return user view with Ctrl+Z."
            out = self.conn.send_command_timing(command, read_timeout=120)
        finally:
            self.busy = False
        try:
            self.last_prompt = self.conn.find_prompt()
        except Exception:
            pass
        for m in ERROR_MARKERS:
            if m in out:
                raise RuntimeError("设备返回错误: " + out.strip()[:300])
        return out

    def write_raw(self, text):
        try:
            self.conn.write_channel(text)
        except Exception:
            pass

    def drain(self):
        try:
            self.conn.clear_buffer()
        except Exception:
            pass

    def save(self):
        self.busy = True
        try:
            out = self.conn.save_config()
        except Exception:
            out = self.conn.send_command_timing("save", read_timeout=30)
        finally:
            self.busy = False
        try:
            self.last_prompt = self.conn.find_prompt()
        except Exception:
            pass
        return out or "saved"

    def interrupt(self, seq="\x03"):
        try:
            self.conn.write_channel(seq)
            time.sleep(0.3)
            out = self.conn.read_channel()
            try:
                self.last_prompt = self.conn.find_prompt()
            except Exception:
                pass
            return out
        except Exception as exc:  # noqa: BLE001
            return str(exc)

    def close(self):
        try:
            self.conn.disconnect()
        except Exception:
            pass


class TerminalSession(BaseSession):
    """Telnet / Console 共用：按提示符收发。"""

    def open(self):
        raise NotImplementedError

    def read_some(self):
        raise NotImplementedError

    def write(self, text):
        raise NotImplementedError

    def shutdown(self):
        pass

    def connect(self):
        self.open()
        time.sleep(0.3)
        # 有些设备（eNSP 控制台、串口终端）不会主动发提示符，敲个回车唤醒
        self.write("\r\n")
        text = self.collect(3.0, stop=r"[Uu]sername|[Ll]ogin\s*:|[Pp]assword")
        if re.search(r"[Uu]sername|[Ll]ogin\s*:", text):
            self.write(str(self.cfg.get("username") or "") + "\r\n")
            text = self.collect(3.0, stop=r"[Pp]assword")
        if re.search(r"[Pp]assword", text):
            self.write(str(self.cfg.get("password") or "") + "\r\n")
            text = self.collect(3.0)
        if not ends_with_prompt(text):
            text += self.read_until_prompt(8.0)
        self.last_prompt = extract_prompt(text)

    def collect(self, timeout, stop=None):
        """读一段时间；一旦出现 stop 正则或提示符就提前返回。"""
        deadline = time.monotonic() + timeout
        buf = ""
        while time.monotonic() < deadline:
            chunk = self.read_some()
            if chunk:
                buf += chunk
                if stop and re.search(stop, buf):
                    return buf
                if ends_with_prompt(buf):
                    return buf
            else:
                time.sleep(0.05)
        return buf

    def read_until_prompt(self, timeout=12.0, echo=None, allow_more=False):
        """读到提示符为止。

        刚写入命令时，缓冲区里可能还留着上一条命令的旧提示符，
        所以要先看到本条命令的回显，才认提示符（没回显的设备 1.2s 后放行）。
        """
        deadline = time.monotonic() + timeout
        start = time.monotonic()
        buf = ""
        seen_echo = not echo
        while time.monotonic() < deadline:
            chunk = self.read_some()
            if chunk:
                buf += chunk
                if not seen_echo and echo and echo in buf:
                    seen_echo = True
                for marker in MORE_MARKERS:
                    if marker in buf:
                        if allow_more:
                            self.more = True
                            return buf
                        self.write(" ")
                        buf = buf.replace(marker, "")
                        deadline = time.monotonic() + timeout
                        break
                probe = PARTIAL_ANSI_RE.sub("", ANSI_RE.sub("", buf)).rstrip()
                if ends_with_prompt(probe) and (
                    seen_echo or (time.monotonic() - start) > 1.2
                ):
                    return buf
            else:
                time.sleep(0.05)
        raise RuntimeError("等待提示符超时，最后收到: " + repr(buf[-200:]))

    def clean_output(self, raw, command=None):
        lines = []
        for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            # 回显行可能带提示符前缀，如 <Huawei>display vlan
            probe = re.sub(r"^[<\[][^>\]\r\n]*[>\]]", "", line.strip())
            if command and probe.strip() == command.strip():
                continue
            lines.append(line)
        while lines and not lines[-1].strip():
            lines.pop()
        if lines and PROMPT_LINE.match(lines[-1]):
            lines.pop()
        text = "\n".join(lines).strip()
        for marker in MORE_MARKERS:
            text = text.replace(marker, "")
        text = ANSI_RE.sub("", text)
        text = PARTIAL_ANSI_RE.sub("", text)
        return text

    def continue_page(self):
        """按空格翻到下一页。"""
        self.more = False
        self.write(" ")
        raw = self.read_until_prompt(allow_more=True, timeout=12.0)
        self.last_prompt = extract_prompt(raw) or self.last_prompt
        return self.clean_output(raw)

    def write_raw(self, text):
        try:
            self.write(text)
        except Exception:
            pass

    def save(self):
        """保存配置，自动回答 (y/n) 确认。"""
        self.more = False
        self.busy = True
        raw = ""
        try:
            self.drain()
            self.write("save\r\n")
            # 部分设备（如 eNSP AR）打印 (y/n) 后立刻回到提示符，不会等确认；
            # 这里按普通命令读，是否真的保存由调用方根据输出判断
            try:
                raw = self.read_until_prompt(timeout=30.0, echo="save")
            except RuntimeError:
                raw = ""
        finally:
            self.busy = False
        self.last_prompt = extract_prompt(raw) or self.last_prompt
        return self.clean_output(raw)

    def drain(self):
        """把缓冲区里已有的数据读干净，避免读到上一条命令的旧提示符。"""
        try:
            for _ in range(50):
                if not self.read_some():
                    break
        except Exception:
            pass

    def interrupt(self, seq="\x03"):
        """发控制字符，回到提示符。"""
        self.more = False
        self.drain()
        self.write(seq)
        time.sleep(0.25)
        try:
            raw = self.read_until_prompt(timeout=5.0)
        except RuntimeError:
            raw = ""
        self.last_prompt = extract_prompt(raw) or self.last_prompt
        return self.clean_output(raw)

    def run(self, command, page=False):
        self.more = False
        stripped = str(command or "").strip().lower()
        # system-view 幂等：已经在系统视图 [xxx] 时再发会报 Unrecognized command，
        # 直接当作成功返回，避免模型误判后把后续命令打乱
        if stripped == "system-view" and str(self.last_prompt or "").startswith("["):
            return "Enter system view, return user view with Ctrl+Z."
        # 用户视图下再 quit 会直接退出登录（设备回到 login 界面，会话报废），
        # 这里当作空操作，保持会话可用
        if stripped in ("quit", "return", "q") and str(self.last_prompt or "").startswith("<"):
            return ""
        self.busy = True
        try:
            # 上一条命令若被中断/超时，缓冲区可能还留着它的尾巴，先排空
            self.drain()
            self.write(command + "\r\n")
            raw = self.read_until_prompt(echo=command.strip(), allow_more=page)
        finally:
            self.busy = False
        self.last_prompt = extract_prompt(raw) or self.last_prompt
        text = self.clean_output(raw, command)
        # 末尾若仍残留提示符（可能夹带不可见字符），从尾部整体裁掉
        while True:
            m = END_PROMPT.search(text)
            if not m or m.end() != len(text):
                break
            head = text[: m.start()]
            nl = head.rfind("\n")
            text = (head[:nl] if nl >= 0 else "").rstrip()
        for m in ERROR_MARKERS:
            if m in text:
                raise RuntimeError("设备返回错误: " + text[:300])
        return text

    def close(self):
        self.shutdown()


IAC = 255
WILL, WONT, DO, DONT = 251, 252, 253, 254


class MiniTelnet:
    """Python 3.13+ 已移除 telnetlib，这里用 socket 实现最小可用子集。"""

    def __init__(self, host: str, port: int, timeout: float = 10.0):
        import socket as _socket

        self.sock = _socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(0.05)

    def _negotiate(self, data: bytes) -> bytes:
        out = bytearray()
        i = 0
        n = len(data)
        while i < n:
            b = data[i]
            if b == IAC and i + 2 < n:
                cmd, opt = data[i + 1], data[i + 2]
                if cmd == WILL:
                    self.sock.sendall(bytes([IAC, DONT, opt]))
                elif cmd == DO:
                    self.sock.sendall(bytes([IAC, WONT, opt]))
                i += 3
                continue
            out.append(b)
            i += 1
        return bytes(out)

    def read_very_eager(self) -> bytes:
        data = b""
        while True:
            try:
                chunk = self.sock.recv(4096)
            except Exception:
                break
            if not chunk:
                raise EOFError()
            data += chunk
        return self._negotiate(data) if data else b""

    def write(self, payload: bytes) -> None:
        self.sock.sendall(payload)

    def close(self) -> None:
        try:
            self.sock.close()
        except Exception:
            pass


class TelnetSession(TerminalSession):
    def open(self):
        self.conn = MiniTelnet(
            str(self.cfg["host"]), int(self.cfg.get("port") or 23), timeout=10
        )
        # eNSP 设备不主动发 banner，敲一下回车才吐提示符
        try:
            self.conn.write(b"\r\n")
        except Exception:
            pass

    def read_some(self):
        try:
            return self.conn.read_very_eager().decode(self.encoding, "replace")
        except EOFError:
            return ""

    def write(self, text):
        self.conn.write(text.encode(self.encoding, "replace"))

    def shutdown(self):
        try:
            self.conn.close()
        except Exception:
            pass


class ConsoleSession(TerminalSession):
    def open(self):
        try:
            import serial
        except ImportError:
            raise RuntimeError("本地未安装 pyserial，请执行 pip install pyserial")
        cfg = self.cfg.get("console") or {}
        if cfg.get("transport", "tcp") == "serial":
            url = str(cfg.get("device") or "/dev/ttyUSB0")
        else:
            url = "socket://" + str(cfg.get("host") or self.cfg["host"]) + ":" + str(cfg.get("port") or 4001)
        self.conn = serial.serial_for_url(url, baudrate=int(cfg.get("baud") or 9600), timeout=0.2)

    def read_some(self):
        data = self.conn.read(4096) or b""
        return data.decode(self.encoding, "replace")

    def write(self, text):
        self.conn.write(text.encode(self.encoding, "replace"))
        self.conn.flush()

    def shutdown(self):
        try:
            self.conn.close()
        except Exception:
            pass


def _prepare_device(session, cfg):
    """连接后做两件事：关终端日志、确保 LLDP 开启。

    1) undo terminal monitor：设备会往当前会话打异步日志
       （如 %%01CFM/4/SAVE: The current configuration has been changed），
       这些日志会插在提示符前后，导致等待提示符超时。
    2) LLDP：没开会拓扑画不出链路。
    """
    if str(cfg.get("vendor") or "huawei").lower() not in ("huawei", "h3c", "hp"):
        return
    for cmd in ("undo terminal monitor", "undo terminal debugging", "undo terminal trapping", "undo terminal trap", "undo terminal log"):
        try:
            session.run(cmd)
        except Exception:  # noqa: BLE001
            pass
    _ensure_lldp(session, cfg)


def _ensure_lldp(session, cfg):
    """华为设备首次连接时确保 LLDP 已开启，否则拓扑没有链路。"""
    if str(cfg.get("vendor") or "huawei").lower() not in ("huawei", "h3c", "hp"):
        return
    try:
        out = session.run("display lldp neighbor brief") or ""
        if "Error" not in out and "Unrecognized" not in out:
            return  # 已经有 LLDP，不折腾
    except Exception:  # noqa: BLE001
        pass
    for cmd in ("system-view", "lldp enable", "return"):
        try:
            session.run(cmd)
        except Exception:  # noqa: BLE001
            pass


def build_session(cfg):
    driver = str(cfg.get("driver") or "netmiko").lower()
    if driver in ("netmiko", "ssh"):
        s = SshSession(cfg)
        _prepare_device(s, cfg)
        return s
    if driver == "telnet":
        s = TelnetSession(cfg)
        s.connect()
        _prepare_device(s, cfg)
        return s
    if driver == "console":
        s = ConsoleSession(cfg)
        s.connect()
        return s
    raise RuntimeError("不支持的驱动: " + driver)


# ------------------------------------------------------------------ HTTP 层
class Handler(BaseHTTPRequestHandler):
    server_version = "NetAIAgent/" + VERSION

    def log_message(self, fmt, *args):  # 安静一点
        pass

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8"))

    def do_GET(self):
        if self.path == "/health":
            self._json({"ok": True, "version": VERSION, "sessions": len(SESSIONS)})
        elif self.path == "/sessions":
            self._json({"sessions": list(SESSIONS.keys())})
        elif self.path == "/capabilities":
            caps = {"version": VERSION}
            try:
                import netmiko

                caps["netmiko"] = getattr(netmiko, "__version__", "ok")
            except Exception as exc:  # noqa: BLE001
                caps["netmiko"] = "缺失: " + str(exc)[:80]
            try:
                import serial

                caps["pyserial"] = getattr(serial, "__version__", "ok")
            except Exception as exc:  # noqa: BLE001
                caps["pyserial"] = "缺失: " + str(exc)[:80]
            try:
                import telnetlib  # noqa: F401

                caps["telnetlib"] = "可用"
            except Exception:  # noqa: BLE001
                caps["telnetlib"] = "已移除(Python3.13+)，使用内置 MiniTelnet"
            self._json(caps)
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        try:
            data = self._body()
        except Exception as exc:
            self._json({"ok": False, "error": "请求体解析失败: " + str(exc)}, 400)
            return

        path = self.path.rstrip("/")
        try:
            if path == "/connect":
                key = (data.get("driver"), data.get("host"), data.get("port"))
                # 同一端点直接复用已有会话：避免重复连接把正在用的会话挤掉，
                # 进而导致拓扑采集拿到失效 session 而采不到数据。
                with LOCK:
                    for existing, k in list(SESSION_KEY.items()):
                        if k == key and existing in SESSIONS:
                            sess = SESSIONS[existing]
                            try:
                                prompt = sess.prompt()
                            except Exception:  # noqa: BLE001
                                prompt = ""
                            self._json({"ok": True, "session": existing, "prompt": prompt, "reused": True})
                            return

                session = build_session(data)
                sid = uuid.uuid4().hex[:12]
                with LOCK:
                    olds = [s for s, k in SESSION_KEY.items() if k == key]
                    while len(olds) >= 2:
                        victim = olds.pop(0)
                        stale = SESSIONS.pop(victim, None)
                        SESSION_KEY.pop(victim, None)
                        try:
                            stale.close()
                        except Exception:
                            pass
                    SESSIONS[sid] = session
                    SESSION_KEY[sid] = key
                self._json({"ok": True, "session": sid, "prompt": session.prompt()})

            elif path == "/exec":
                sid = data.get("session")
                with LOCK:
                    session = SESSIONS.get(sid)
                if not session:
                    self._json({"ok": False, "error": "会话不存在或已关闭"}, 404)
                    return
                out = session.run(data.get("command") or "", page=bool(data.get("page")))
                self._json(
                    {"ok": True, "output": out, "prompt": session.prompt(), "more": bool(session.more)}
                )

            elif path == "/save":
                sid = data.get("session")
                with LOCK:
                    session = SESSIONS.get(sid)
                if not session:
                    self._json({"ok": False, "error": "会话不存在或已关闭"}, 404)
                    return
                out = session.save()
                self._json(
                    {"ok": True, "output": out, "prompt": session.prompt(), "more": False}
                )

            elif path == "/more":
                sid = data.get("session")
                with LOCK:
                    session = SESSIONS.get(sid)
                if not session:
                    self._json({"ok": False, "error": "会话不存在或已关闭"}, 404)
                    return
                out = session.continue_page()
                self._json(
                    {"ok": True, "output": out, "prompt": session.prompt(), "more": bool(session.more)}
                )

            elif path == "/interrupt":
                sid = data.get("session")
                with LOCK:
                    session = SESSIONS.get(sid)
                if not session:
                    self._json({"ok": False, "error": "会话不存在或已关闭"}, 404)
                    return
                seq = "\x1a" if str(data.get("key") or "c").lower() == "z" else "\x03"
                if session.busy:
                    # 命令正在跑：只发控制字符，由那条命令自己收尾，避免两个线程抢读
                    session.send_break(seq)
                    self._json(
                        {"ok": True, "output": "", "prompt": session.prompt(),
                         "more": False, "interrupted": True}
                    )
                else:
                    out = session.interrupt(seq)
                    self._json(
                        {"ok": True, "output": out, "prompt": session.prompt(),
                         "more": False, "interrupted": False}
                    )

            elif path == "/snapshot":
                sid = data.get("session")
                with LOCK:
                    session = SESSIONS.get(sid)
                if not session:
                    self._json({"ok": False, "error": "会话不存在或已关闭"}, 404)
                    return
                self._json({"ok": True, "config": session.snapshot()})

            elif path == "/close":
                sid = data.get("session")
                with LOCK:
                    session = SESSIONS.pop(sid, None)
                    SESSION_KEY.pop(sid, None)
                if session:
                    session.close()
                self._json({"ok": True})

            else:
                self._json({"ok": False, "error": "not found"}, 404)
        except Exception as exc:  # noqa: BLE001
            payload = {"ok": False, "error": str(exc)[:400]}
            try:
                sid = data.get("session") if isinstance(data, dict) else None
                sess = SESSIONS.get(sid) if sid else None
                if sess is not None:
                    payload["prompt"] = sess.prompt()
            except Exception:
                pass
            self._json(payload, 200)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8787)
    args = ap.parse_args()

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print("NetAI 本地代理 v" + VERSION + " 监听 http://" + args.host + ":" + str(args.port))
    print("网页设置里填这个地址即可。Ctrl+C 退出。")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已退出")


if __name__ == "__main__":
    main()
