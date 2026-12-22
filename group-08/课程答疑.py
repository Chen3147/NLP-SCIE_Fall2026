"""本机课程答疑服务。在项目的虚拟环境中运行，关闭窗口即停止。"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from urllib.parse import unquote
import hashlib
import json
import os
import shutil
import webbrowser
import windows_key

from rag_core import CourseQA, answer, definition_answer

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORT = 17837
BUILD = hashlib.sha256(b"".join((ROOT / name).read_bytes() for name in
    ("课程答疑.py", "rag_core.py", "answer_prompt.py", "lecture_cache.py", "windows_key.py"))).hexdigest()[:12]
URL = f"http://{HOST}:{PORT}"
files = {p.name: p for p in sorted(ROOT.glob("*.pdf"))}
key_lock = Lock()
storage_error = False
try:
    key = windows_key.load()
except (OSError, UnicodeError):
    key = ""
    storage_error = True
remembered = bool(key)
key = key or os.environ.get("OPENAI_API_KEY", "").strip()


def key_state():
    return dict(configured=bool(key), remembered=remembered, storage_error=storage_error)


state = {"build": BUILD, "status": "正在加载课件", "ready": False}
busy = Lock()


def prepare():
    global course
    try:
        course = CourseQA(ROOT, lambda message: state.update(status=message))
        state.update(status="课件已就绪", ready=True, count=len(course.chunks))
    except (Exception, SystemExit) as exc:
        print("加载失败", exc, flush=True)
        state.update(status="课件加载失败，请查看启动窗口并重启", failed=True)


class Handler(BaseHTTPRequestHandler):
    def send(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        return self.headers.get("Host") == f"{HOST}:{PORT}"

    def do_GET(self):
        if not self.allowed():
            return self.send_error(403)
        if self.path == "/state":
            return self.send(dict(state, files=list(files), **key_state()))
        if self.path == "/":
            path = ROOT / "答疑界面.html"
            mime = "text/html; charset=utf-8"
        elif self.path.startswith("/pdf/"):
            path = files.get(unquote(self.path[5:]))
            mime = "application/pdf"
        else:
            return self.send_error(404)
        if not path or not path.is_file():
            return self.send_error(404)
        with path.open("rb") as stream:
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(path.stat().st_size))
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            shutil.copyfileobj(stream, self.wfile)

    def do_POST(self):
        global key, remembered, storage_error
        if not self.allowed() or self.headers.get("Origin") != URL or self.headers.get("X-Course") != "1":
            return self.send_error(403)
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 20000:
                raise ValueError
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError
        except (ValueError, TypeError):
            return self.send_error(400)
        if self.path == "/key":
            value = data.get("key")
            if not isinstance(value, str) or len(value)>1000:
                return self.send_error(400)
            remember = data.get("remember")
            if not isinstance(remember, bool):
                return self.send({"error":"请刷新网页后重试。"}, 400)
            with key_lock:
                value = value.strip()
                if data.get("reuse") is True:
                    value = key
                    if not value:
                        return self.send({"error":"请输入密钥。"}, 400)
                try:
                    if remember and value:
                        windows_key.save(value)
                    else:
                        windows_key.clear()
                except OSError:
                    return self.send({"error":"无法更新本机密钥，原设置未更改。"}, 500)
                key = value
                remembered = bool(remember and value)
                storage_error = False
                return self.send(key_state())
        if self.path != "/ask":
            return self.send_error(404)
        question = data.get("q")
        if not isinstance(question, str) or not 0<len(question.strip())<=1500:
            return self.send({"error":"请输入 1 至 1500 个字符。"},400)
        if not state["ready"] or not busy.acquire(False):
            return self.send({"error":"模型正在准备或处理上一题，请稍后再试。"},409)
        refs = []
        try:
            api_key = key
            refs = course.search(question.strip())
            if not api_key:
                direct = definition_answer(question, refs)
                if direct:
                    return self.send({"refs":refs, "answer":direct, "estimated_usd":0.0, "method":"extract"})
                return self.send({"refs":refs,"error":"已找到课件依据。请设置 API 密钥后重试生成回答。"})
            text, cost = answer(question.strip(), refs, api_key)
            self.send({"refs":refs, "answer":text, "estimated_usd":cost, "method":"extract" if cost == 0 else "model"})
        except (ConnectionError, BrokenPipeError):
            pass
        except Exception as exc:
            code = getattr(exc, "status_code", None)
            print("请求失败", type(exc).__name__, code, flush=True)
            msg = {401:"密钥验证失败，请重新设置。",429:"请检查 API 余额或稍后重试。",403:"请检查 API 访问权限。"}.get(
                code, "生成回答失败，请检查网络和 API 配置。" if refs else "检索失败，请检查启动窗口。")
            self.send({"error":msg,"refs":refs})
        finally:
            busy.release()


if __name__ == "__main__":
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        from urllib.request import urlopen
        with urlopen(URL+"/state", timeout=3) as resp:
            if json.load(resp).get("build") == BUILD:
                if "--no-browser" not in __import__("sys").argv:
                    webbrowser.open(URL)
                raise SystemExit
        raise SystemExit("检测到不同版本，请先关闭原课程答疑服务窗口，重新启动。")
    print("课程答疑已启动", URL, "关闭本窗口可停止服务。", flush=True)
    Thread(target=prepare, daemon=True).start()
    if "--no-browser" not in __import__("sys").argv:
        webbrowser.open(URL)
    with server:
        server.serve_forever()

