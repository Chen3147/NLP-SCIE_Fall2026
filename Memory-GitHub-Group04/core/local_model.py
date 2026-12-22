"""On-demand CPU inference through the bundled llama.cpp runner."""

import atexit
from contextlib import contextmanager
import os
from pathlib import Path
import socket
import subprocess
from threading import Lock
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

MODEL_DIR = Path(__file__).resolve().parents[1] / "models"
MODEL_FILE = MODEL_DIR / "qwen2.5-1.5b-instruct-q4_k_m.gguf"
MODEL_ID = "qwen2.5-1.5b-instruct"
MODEL_LABEL = "通义千问 2.5（本地）"
_start_lock = Lock()
_active = set()
_shutting_down = False


def runner_path():
    return next((MODEL_DIR / "runtime").rglob("llama-server.exe"), None)


def installed():
    return MODEL_FILE.is_file() and MODEL_FILE.stat().st_size == 1_117_320_736 and runner_path() is not None


def _stop(process):
    if process.poll() is None:
        process.terminate()
    process.wait(timeout=5)


@atexit.register
def stop_local_models():
    global _shutting_down
    with _start_lock:
        _shutting_down = True
        for process in _active:
            _stop(process)


@contextmanager
def local_endpoint():
    if not installed():
        raise RuntimeError("本地模型文件不完整。请运行「安装本地模型.ps1」后重试。")
    runner = runner_path()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    env = {**os.environ, "NO_PROXY": "127.0.0.1,localhost"}
    with (MODEL_DIR / "runtime.log").open("ab") as output:
        with _start_lock:
            if _shutting_down:
                raise RuntimeError("程序正在关闭。")
            process = subprocess.Popen(
                [str(runner), "-m", str(MODEL_FILE), "--alias", MODEL_ID, "--host", "127.0.0.1",
                 "--port", str(port), "-c", "2048", "-np", "1", "-t", str(min(os.cpu_count() or 4, 6)),
                 "-ngl", "0", "--no-webui"],
                cwd=runner.parent,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            _active.add(process)
        try:
            address = f"http://127.0.0.1:{port}"
            opener = build_opener(ProxyHandler({}))
            deadline = time.monotonic() + 50
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("本地模型启动失败。详细信息见 models/runtime.log。")
                try:
                    with opener.open(address + "/health", timeout=0.8) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    time.sleep(0.25)
            else:
                raise RuntimeError("本地模型加载超时，请重试。")
            yield address + "/v1"
        finally:
            with _start_lock:
                try:
                    _stop(process)
                finally:
                    _active.discard(process)

