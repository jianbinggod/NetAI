"""NetAI 桌面版：内嵌本地代理 + 静态页面，用 Edge 应用窗口显示。

后端（LLM 规划）跑在 Linux 服务器上，这里只做界面和设备连接。
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_TITLE = "NetAI 网络设备智能配置"
UI_PORT = 8790
AGENT_PORT = 8787
BACKEND_DEFAULT = "http://192.168.116.128:8009"


def base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


# 便携版 Python 的 ._pth 不会把脚本目录加入 sys.path，这里手动加
_HERE = str(base_dir())
_MEI = str(getattr(sys, "_MEIPASS", ""))
for _p in (_HERE, _MEI, os.path.join(_HERE, "_internal")):
    if _p and os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)


def port_free(port: int, host: str = "127.0.0.1") -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def start_agent(port: int) -> bool:
    """在后台线程里跑本地设备代理（127.0.0.1:8787）。"""
    try:
        import netai_agent  # 与 exe 同级的模块
    except Exception as exc:  # noqa: BLE001
        print("[agent] 导入失败:", exc)
        return False
    try:
        srv = netai_agent.ThreadingHTTPServer(("127.0.0.1", port), netai_agent.Handler)
    except OSError:
        print("[agent] 端口被占用，复用已有代理")
        return False
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print("[agent] 本地代理已启动 http://127.0.0.1:%d" % port)
    return True


INJECT = """
<script>
(function(){
  try {
    var cur = {};
    try { cur = JSON.parse(localStorage.getItem('netai.agent') || '{}') } catch (e) {}
    cur.enabled = true;
    cur.url = 'http://127.0.0.1:8787';
    localStorage.setItem('netai.agent', JSON.stringify(cur));
  } catch (e) {}
})();
</script>
"""


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):  # 不刷屏
        pass

    def do_GET(self):  # noqa: N802
        # 主页注入「启用内置代理」脚本，用户无需手动切模式
        if self.path in ("/", "/index.html"):
            try:
                index = Path(self.directory) / "index.html"
                html = index.read_text("utf-8")
                if "netai.agent" not in html:
                    html = html.replace("</body>", INJECT + "</body>")
                body = html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return
            except Exception:  # noqa: BLE001
                pass
        super().do_GET()


def start_ui(directory: Path, port: int) -> ThreadingHTTPServer:
    handler = lambda *a, **kw: QuietHandler(*a, directory=str(directory), **kw)  # noqa: E731
    srv = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print("[ui] 界面服务 http://127.0.0.1:%d" % port)
    return srv


def find_browser() -> str | None:
    candidates = [
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def launch_window(url: str):
    exe = find_browser()
    if exe:
        try:
            proc = subprocess.Popen(
                [
                    exe,
                    "--app=" + url,
                    "--window-size=1560,960",
                    "--no-first-run",
                    "--no-default-browser-check",
                ]
            )
            print("[ui] 应用窗口已打开")
            return proc
        except Exception as exc:  # noqa: BLE001
            print("[ui] 启动应用窗口失败:", exc)
    webbrowser.open(url)
    print("[ui] 已在默认浏览器打开，关闭本窗口可退出")
    return None


def ensure_config(web: Path, backend: str) -> None:
    cfg = web / "config.js"
    if cfg.exists():
        return
    cfg.write_text(
        "window.__NETAI_CONFIG__ = {\n  apiBase: \"%s\"\n}\n" % backend, encoding="utf-8"
    )


def main() -> int:
    root = base_dir()
    web = root / "web"
    for cand in (
        root / "web",
        root / "_internal" / "web",
        Path(getattr(sys, "_MEIPASS", root)) / "web",
    ):
        if cand.is_dir():
            web = cand
            break
    if not web.is_dir():
        print("找不到 web 目录:", web)
        input("按回车退出...")
        return 1

    ensure_config(web, BACKEND_DEFAULT)

    if not port_free(AGENT_PORT):
        print("[agent] %d 已被占用（可能已有实例在跑）" % AGENT_PORT)
    start_agent(AGENT_PORT)

    if not port_free(UI_PORT):
        print("[ui] %d 已被占用，界面可能已在运行" % UI_PORT)
    start_ui(web, UI_PORT)

    url = "http://127.0.0.1:%d/" % UI_PORT
    print("=" * 46)
    print("  " + APP_TITLE)
    print("  界面: " + url)
    print("  后端: " + BACKEND_DEFAULT)
    print("  代理: http://127.0.0.1:%d" % AGENT_PORT)
    print("=" * 46)

    launch_window(url)
    print("")
    print("窗口已打开。关闭这个黑窗口即停止本地服务。")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    print("已退出")
    return 0


def run_logged() -> int:
    """任何异常都写进 netai-desktop.log，方便排查闪退。"""
    import traceback

    log = base_dir() / "netai-desktop.log"
    try:
        code = main()
        return code
    except Exception:  # noqa: BLE001
        try:
            with open(log, "a", encoding="utf-8") as fh:
                fh.write("\n=== 启动失败 ===\n")
                fh.write(traceback.format_exc())
        except Exception:
            pass
        raise


if __name__ == "__main__":
    sys.exit(run_logged())
