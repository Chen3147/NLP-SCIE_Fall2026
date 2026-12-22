import os
import json
from urllib.error import URLError
from urllib.request import Request, urlopen

MODEL = os.environ.get("REVIEW_MODEL", "qwen3.5:2b-q4_K_M")
OFFLINE = False


def request_model(instructions, context, response_format, *, max_tokens, timeout=25, model=None):
    if OFFLINE:
        raise URLError("离线模式")
    request = Request(
        "http://127.0.0.1:11434/api/chat",
        data=json.dumps({
            "model": model or MODEL,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
            ],
            "think": False,
            "stream": False,
            "format": response_format,
            "options": {"num_ctx": 4096, "num_predict": max_tokens, "temperature": 0},
        }).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=timeout) as response:
        return json.loads(json.load(response)["message"]["content"])
