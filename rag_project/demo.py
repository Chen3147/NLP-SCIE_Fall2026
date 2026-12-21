"""Loopback-only demo using the course retriever and the original QA pipeline."""
import asyncio
import errno
import json
import http.client
import shutil
import socket
import subprocess
import sys
from contextlib import asynccontextmanager
from functools import lru_cache
from time import perf_counter

import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from model_api import DeepSeek, ModelError
from qa import answer_question
from retrieval import Retriever
from sources import PROJECT, BOOK, LECTURES, render_page, textbook_links


class DemoIndex:
    def __init__(self):
        self.index = Retriever()
        self.pages = set() if self.index.sample else set(self.index.by_page)
        self.can_render = not self.index.sample and bool(shutil.which("pdftoppm"))
        self.available = [k for k, path in LECTURES.items() if self.can_render and path.is_file()]

    @lru_cache(maxsize=16)
    def retrieve(self, question):
        start = perf_counter()
        trace = {}
        main, extra = self.index.search(question, trace=trace)
        trace["ms"] = round((perf_counter() - start) * 1000)
        return main, extra, trace

    def search(self, question):
        return self.retrieve(question)[:2]

    def preview(self, question):
        main, extra, trace = self.retrieve(question)
        chunks = main + extra
        return {
            "trace": trace, "chunks": chunks, "book": bool(BOOK) and self.can_render,
            "available": self.available,
            "links": [] if self.index.sample else textbook_links(question, [c["section"] for c in chunks]),
        }


def generate(index, question, key):
    client = DeepSeek(key)
    client.client = client.client.with_options(timeout=35, max_retries=0)
    result = answer_question(question, client, index)
    return {field: result[field] for field in ("answer", "citations", "reason", "status", "model")}


async def query(request):
    if (request.headers.get("origin") != str(request.base_url).rstrip("/")
            or request.headers.get("content-type") != "application/json"):
        return Response(status_code=403)
    if len(await request.body()) > 18000:
        return Response(status_code=413)
    try:
        data = await request.json()
        question = data.get("question") if isinstance(data, dict) else None
        if not isinstance(question, str) or not question.strip():
            raise ValueError("请输入课程问题。")
        question = question.strip()
        index = request.app.state.index
        if request.url.path == "/api/ask":
            key = data.get("key", "")
            if not isinstance(key, str):
                raise ValueError("密钥格式有误。")
            async with request.app.state.generation:
                result = await run_in_threadpool(generate, index, question, key)
        else:
            result = await run_in_threadpool(index.preview, question)
        return JSONResponse(result, headers={"Cache-Control": "no-store"})
    except (ModelError, ValueError) as error:
        return JSONResponse({"error": str(error)}, status_code=400)


async def page(request):
    source, number = request.path_params["source"], request.path_params["number"]
    if request.app.state.index.index.sample:
        return Response(status_code=404)
    if source == "book" and BOOK and 1 <= number <= 401:
        path = BOOK
    elif (source, number) in request.app.state.index.pages:
        path = LECTURES[source]
    else:
        return Response(status_code=404)
    try:
        image = await run_in_threadpool(render_page, path, number)
        return Response(image, media_type="image/png")
    except (OSError, subprocess.CalledProcessError):
        return Response("原页暂时无法打开。", status_code=404, media_type="text/plain")


async def health(request):
    index = request.app.state.index.index
    return JSONResponse({"app": "nlp-course", "sample": index.sample, "chunks": len(index.chunks),
                         "chapters": len(LECTURES), "dimension": index.vector_index.d})


@asynccontextmanager
async def lifespan(app):
    app.state.index = DemoIndex()
    app.state.generation = asyncio.Lock()
    app.state.index.index.search("准费米能级")
    if hasattr(app.state, "url"):
        print(f"\n演示地址  {app.state.url}\n请保留终端窗口。演示结束时按 Control + C 停止。\n")
        if "--open" in sys.argv:
            asyncio.get_running_loop().call_later(0.6, subprocess.Popen, ["/usr/bin/open", app.state.url])
    yield


app = Starlette(
    lifespan=lifespan,
    middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])],
    routes=[
        Route("/api/health", health),
        Route("/api/search", query, methods=["POST"]),
        Route("/api/ask", query, methods=["POST"]),
        Route("/page/{source}/{number:int}", page),
        Mount("/", app=StaticFiles(directory=PROJECT / "demo_web", html=True)),
    ],
)


def already_running():
    conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=1)
    try:
        conn.request("GET", "/api/health")
        health = json.loads(conn.getresponse().read(1024))
        return isinstance(health, dict) and health.get("app") == "nlp-course"
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        conn.close()


if __name__ == "__main__":
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", 8000))
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE:
                raise
            if "--open" in sys.argv and already_running():
                print("演示服务已在运行，正在打开现有页面。")
                subprocess.run(["/usr/bin/open", "http://127.0.0.1:8000/"], check=True)
                sys.exit(0)
            sock.bind(("127.0.0.1", 0))
        app.state.url = f"http://127.0.0.1:{sock.getsockname()[1]}/"
        uvicorn.Server(uvicorn.Config(app, log_level="warning", proxy_headers=False)).run(sockets=[sock])
