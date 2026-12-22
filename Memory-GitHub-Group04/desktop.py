"""Run the existing Memory application in a dedicated Windows WebView2 window."""

import ctypes
import logging
import os
import runpy
from pathlib import Path
import socket
import subprocess
import sys
from threading import Thread
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener


ROOT = Path(__file__).resolve().parent
DESKTOP = ROOT / ".desktop"
TEMP = ROOT / ".tmp"


def available_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def wait_until_ready(process: subprocess.Popen, url: str):
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 55
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("本地学习服务启动失败。")
        try:
            with opener.open(url + "/_stcore/health", timeout=0.5) as response:
                if response.read() == b"ok":
                    return
        except (URLError, TimeoutError):
            time.sleep(0.15)
    raise RuntimeError("本地学习服务启动超时。")


def run_window(browser=False):
    port = available_port()
    url = f"http://127.0.0.1:{port}"
    python = Path(sys.executable).with_name("python.exe")
    env = {**os.environ, "TEMP": str(TEMP), "TMP": str(TEMP), "PYTHONUTF8": "1",
           "PYTHONDONTWRITEBYTECODE": "1", "WEBVIEW2_USER_DATA_FOLDER": str(DESKTOP / "webview")}
    os.environ["WEBVIEW2_USER_DATA_FOLDER"] = env["WEBVIEW2_USER_DATA_FOLDER"]
    with (DESKTOP / "streamlit.log").open("w", encoding="utf-8") as output:
        server = subprocess.Popen(
            [str(python), "-B", str(ROOT / "desktop.py"), "--serve", str(port)],
            cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=output, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            wait_until_ready(server, url)
            if browser:
                import webbrowser

                print(f"词汇记忆已启动：{url}\n关闭此窗口即可停止。", flush=True)
                webbrowser.open(url)
                server.wait()
                return

            import webview

            webview.settings["ALLOW_DOWNLOADS"] = True
            webview.create_window(
                "词汇记忆 · 英语复习", url, width=1220, height=820, min_size=(760, 540)
            )
            webview.start(gui="edgechromium", storage_path=str(DESKTOP / "webview"), private_mode=False)
        finally:
            server.stdin.close()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


def serve(port: str):
    if Path(sys.executable).parent == ROOT / "runtime":
        # Initialize the portable NumPy build on the main thread before Streamlit.

        os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
        __import__("numpy")
    # The pipe reaches EOF when the window closes, including if its process crashes.
    # This signals the real interpreter behind Windows' virtual-environment redirector.
    def stop_when_window_exits():
        sys.stdin.buffer.read(1)
        from core.local_model import stop_local_models

        try:
            stop_local_models()
        finally:
            os._exit(0)

    Thread(target=stop_when_window_exits, daemon=True).start()
    sys.argv = ["streamlit", "run", "app.py", "--server.address", "127.0.0.1",
                "--server.port", port, "--server.headless", "true"]
    runpy.run_module("streamlit", run_name="__main__")


def main(browser=False):
    try:
        DESKTOP.mkdir(exist_ok=True)
        TEMP.mkdir(exist_ok=True)
        os.environ["TEMP"] = os.environ["TMP"] = str(TEMP)
        logging.basicConfig(filename=DESKTOP / "desktop.log", encoding="utf-8", level=logging.INFO)
        run_window(browser=browser)
    except KeyboardInterrupt:
        return 0
    except Exception as error:
        logging.exception("Memory desktop startup failed")
        ctypes.windll.user32.MessageBoxW(
            None, f"Memory 启动失败：{error}\n\n日志位置：{DESKTOP}", "Memory", 0x10
        )
        return 1
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--serve"]:
        serve(sys.argv[2])
    else:
        sys.exit(main(browser="--browser" in sys.argv[1:]))

