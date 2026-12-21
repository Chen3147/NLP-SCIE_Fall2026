import json
import os
import subprocess
import sys

from openai import OpenAI

MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")
BASE_URL = "https://api.deepseek.com"
MAX_TOKENS = 1600
KEYCHAIN_SERVICE = "org.nlp-rag.deepseek"


class ModelError(RuntimeError):
    pass


def keychain_api_key():
    if sys.platform != "darwin":
        return ""
    try:
        result = subprocess.run(
            ["/usr/bin/security", "find-generic-password", "-a", "deepseek", "-s", KEYCHAIN_SERVICE, "-w"],
            capture_output=True, text=True, timeout=12,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def create_client(api_key=None):
    key = (api_key or "").strip() or os.environ.get("DEEPSEEK_API_KEY", "").strip() or keychain_api_key()
    if not key:
        raise ModelError("请在页面输入 DeepSeek API Key、设置 DEEPSEEK_API_KEY，或使用 macOS 钥匙串。")
    return OpenAI(
        api_key=key, base_url=BASE_URL, timeout=45, max_retries=2,
    )


class DeepSeek:
    def __init__(self, api_key=None):
        self.client = create_client(api_key)

    def generate(self, system_prompt, payload, max_tokens=MAX_TOKENS):
        from openai import APIConnectionError, APIStatusError

        try:
            response = self.client.chat.completions.create(
                model=MODEL,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ],
                response_format={"type": "json_object"},
                extra_body={"thinking": {"type": "disabled"}},
                stream=False,
                max_tokens=max_tokens,
            )
        except APIConnectionError as exc:
            raise ModelError("连接 DeepSeek 失败或超时，请检查网络后重试。") from exc
        except APIStatusError as exc:
            messages = {
                400: "DeepSeek 拒绝了请求参数。",
                401: "DeepSeek API Key 无效。",
                402: "DeepSeek 账户余额不足。",
                403: "DeepSeek 拒绝了此账号或网络的访问。",
                429: "DeepSeek 请求过于频繁，请稍后重试。",
            }
            raise ModelError(messages.get(exc.status_code, f"DeepSeek 服务返回 HTTP {exc.status_code}。")) from exc
        if not response.choices:
            return "", None, response.model, None
        choice = response.choices[0]
        usage = response.usage.model_dump() if response.usage is not None else None
        return choice.message.content or "", choice.finish_reason, response.model, usage
