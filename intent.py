"""Model-first intent reading, with program-only validation and tool-free replies.

The structured decisions come from the language model. This module checks the
shape and the safety of that output; the caller still checks permissions and
facts against the real library state.
"""

from __future__ import annotations

import re

from learning import ollama_client
from decision_prompt import (CHAT_PROMPT, CLARIFY_PROMPT, FOLLOWUP_PROMPT, INTENT_PROMPT,
                             OFFER_PROMPT)
from seat_request import COUNT, FEATURE_PATTERNS, NUM, number

DOMAINS = ("馆务", "学习", "闲聊", "其他", "不清楚")
OFFER_REPLIES = ("接受", "拒绝", "无关", "无提议")
SERVICES = ("图书馆空位", "靠窗空位", "查书", "无")

INTENT_SCHEMA = {
    "type": "object",
    "properties": {
        "domain": {"type": "string", "enum": list(DOMAINS)},
        "followup": {"type": "boolean"},
        "offer_reply": {"type": "string", "enum": list(OFFER_REPLIES)},
    },
    "required": ["domain", "followup", "offer_reply"],
}
FOLLOWUP_SCHEMA = {
    "type": "object",
    "properties": {"query": {"type": "string"}},
    "required": ["query"],
}
CHAT_SCHEMA = {
    "type": "object",
    "properties": {
        "service": {"type": "string", "enum": list(SERVICES)},
        "reply": {"type": "string"},
    },
    "required": ["service", "reply"],
}
CLARIFY_SCHEMA = {
    "type": "object",
    "properties": {"reply": {"type": "string"}},
    "required": ["reply"],
}
OFFER_SCHEMA = {
    "type": "object",
    "properties": {"offer_reply": {"type": "string", "enum": ["接受", "拒绝", "无关"]}},
    "required": ["offer_reply"],
}

# A program-side permission check: a resolve/rewrite may never grant an action.
WRITE_ACTION = re.compile(
    r"(?:选|换|退|订|占|分|留|预[约定]|分?配)座|预约|预订|帮我选|帮我订|帮我占|安排.{0,4}座"
)
UNRESOLVED = re.compile(r"那.{0,8}呢")
FLOOR_TOKEN = re.compile(rf"(?<!哪)({NUM})\s*(?:楼|层|[Ff])")
ADJACENT = re.compile(r"连[座坐]")
FACILITY_SYNONYMS = {
    "卫生间": re.compile(r"卫生间|洗手间|厕所|盥洗室|WC", re.I),
    "饮水机": re.compile(r"饮水机|接水|打水|喝水|饮用水"),
    "还书点": re.compile(r"还书点|还书处|还书|在哪还|哪里还|去哪还|怎么还"),
    "借书点": re.compile(r"借书点|借书处|取书点|借书|在哪取|哪里取|去哪取"),
    "服务台": re.compile(r"服务台|总服务台"),
}
QUESTION = re.compile(r"[?？]|要不要|是不是|能不能|可不可以|好吗|行吗|想不想|需要我|请问")
WEATHER_WORDS = ("天气", "阳光", "太阳", "下雨", "雨天", "下雪", "雪", "晴", "阴", "风", "气温", "热", "冷", "晒")
ENVIRONMENT_WORDS = ("灯光", "空调", "温度", "书架", "馆内", "现场", "人多", "热闹", "满座", "闭馆", "开门", "座位", "空位", "安静")
ACTION_CLAIMS = re.compile(
    r"已经|已分配|已查到|已查|(?<![不没未别])查了|我查到|我查了|我看了|我这边|现场|"
    r"空位|座位|预约|分配|选座|退座|换座"
)
REFUSAL = re.compile(r"查不到|不知道|无法|不能|没办法|帮不了|做不到|不清楚|没法|没有这个|没有.{0,4}信息")


def _ask(prompt, context, schema, *, max_tokens, timeout, model_id):
    try:
        data = ollama_client.request_model(
            prompt, context, schema,
            max_tokens=max_tokens, timeout=timeout, model=model_id,
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return data if isinstance(data, dict) else None


def _has_offer(context):
    value = context.get("待确认提议")
    return isinstance(value, str) and bool(value.strip())


def offer_response(question, pending_display, last_answer, model_id):
    """A focused check for the one stateful question: is this reply the offer?"""
    context = {"当前学生的话": question, "待确认提议": pending_display}
    if last_answer:
        context["上一轮知伴的回复"] = last_answer[:240]
    data = _ask(OFFER_PROMPT, context, OFFER_SCHEMA,
                max_tokens=20, timeout=5, model_id=model_id)
    value = data.get("offer_reply") if data else None
    return value if value in {"接受", "拒绝", "无关"} else None


def classify(question, context, model_id):
    """Ask the model what the whole utterance is doing, then check the answer shape."""
    data = _ask(INTENT_PROMPT, context, INTENT_SCHEMA,
                max_tokens=40, timeout=8, model_id=model_id)
    if data is None:
        return None
    domain, followup, offer_reply = data.get("domain"), data.get("followup"), data.get("offer_reply")
    if domain not in DOMAINS or type(followup) is not bool or offer_reply not in OFFER_REPLIES:
        return None
    if not _has_offer(context):
        offer_reply = "无提议"
    return {"domain": domain, "followup": followup, "offer_reply": offer_reply}


def _floors(text):
    return {number(match.group(1)) for match in FLOOR_TOKEN.finditer(text)}


def _feature_keys(text):
    return {key for key, pattern in FEATURE_PATTERNS.items() if re.search(pattern, text)}


def _counts(text):
    return [number(match.group(1)) for match in COUNT.finditer(text)]


def _facility_in(facility, text):
    pattern = FACILITY_SYNONYMS.get(facility)
    return bool(pattern and pattern.search(text))


def _book_ok(expected, query, books):
    titles = set(re.findall(r"《([^》]+)》", expected))
    if set(re.findall(r"《([^》]+)》", query)) - titles:
        return False
    for title, author in books:
        if f"《{title}》" in expected and author and author in expected:
            if title not in query or author not in query:
                return False
    return True


def _consistent(query, expected, previous):
    """Reject a rewrite that drops, changes or invents hard conditions."""
    if _floors(query) != _floors(expected):
        return False
    if _feature_keys(query) != _feature_keys(expected):
        # Dropping a condition or inventing an extra one are both wrong.
        return False
    if set(_counts(query)) != set(_counts(expected)):
        return False
    if bool(ADJACENT.search(query)) != bool(ADJACENT.search(expected)):
        return False
    if getattr(previous, "kind", "") == "place":
        facility = getattr(previous, "facility", "")
        if facility and not _facility_in(facility, query):
            return False
    if getattr(previous, "kind", "") == "book":
        if not _book_ok(expected, query, getattr(previous, "books", ())):
            return False
    return True


def _read_only_query(query):
    return not WRITE_ACTION.search(query) and not UNRESOLVED.search(query)


def validate_followup(question, model_query, expected, previous=None):
    """Keep the model rewrite when the program can verify it; otherwise repair."""
    raw = model_query.strip() if isinstance(model_query, str) else ""
    query = raw
    if query and (len(query) > 160 or "\n" in query or not _read_only_query(query)):
        query = ""
    if expected:
        if query and _consistent(query, expected, previous):
            return query, "model"
        return expected, "fallback" if raw else "rules"
    return (query, "model") if query else ("", None)


def resolve_followup(question, context, model_id):
    data = _ask(FOLLOWUP_PROMPT, context, FOLLOWUP_SCHEMA,
                max_tokens=60, timeout=8, model_id=model_id)
    return data.get("query") if data and isinstance(data.get("query"), str) else None


def _reply_issue(reply, question, context, domain):
    if not isinstance(reply, str):
        return "回复必须是文本。"
    text = reply.strip()
    if len(text) < 2 or len(text) > 60:
        return "回复长度必须在 2 到 60 字之间。"
    if "\n" in text or "\r" in text:
        return "回复只能有一句。"
    if QUESTION.search(text):
        return "回复不要提问或邀请，不要出现“要不要/是不是/可以吗/请问”。"
    known = question + "".join(
        str(value) for key, value in context.items()
        if key not in {"校验反馈", "领域", "回应提议"} and isinstance(value, str)
    )
    for digits in re.findall(r"\d+", text):
        if digits not in known:
            return f"回复不能编造学生没提到的数字（{digits}）。"
    for word in WEATHER_WORDS:
        if word in text and word not in known:
            return f"回复不能编造学生没提到的天气情况（{word}）。"
    for word in ENVIRONMENT_WORDS:
        if word in text and word not in known:
            return f"回复不能猜测学生没提到的馆内环境（{word}）。"
    claimed = ACTION_CLAIMS.search(text)
    if claimed:
        return f"回复不能声称查询过、发生过或执行过任何事（{claimed.group(0)}）。"
    if domain == "其他" and not REFUSAL.search(text):
        return "学生要求的是知伴做不到的事，回复必须明确说明查不到或帮不上。"
    return None


def chat(question, context, model_id, *, domain=None, offer_reply=None):
    """Write a short acknowledgement and choose a read-only follow-up service."""
    call_context = dict(context)
    if domain:
        call_context["领域"] = domain
    if offer_reply and offer_reply != "无提议":
        call_context["回应提议"] = offer_reply
    data = _ask(CHAT_PROMPT, call_context, CHAT_SCHEMA,
                max_tokens=100, timeout=15, model_id=model_id)
    if data is not None and data.get("service") in SERVICES:
        issue = _reply_issue(data.get("reply"), question, call_context, domain)
        if issue is None:
            return {"service": data["service"], "reply": data["reply"].strip()}
        feedback = dict(call_context)
        feedback["校验反馈"] = issue
        retry = _ask(CHAT_PROMPT, feedback, CHAT_SCHEMA,
                     max_tokens=100, timeout=15, model_id=model_id)
        if retry is not None and retry.get("service") in SERVICES:
            if _reply_issue(retry.get("reply"), question, feedback, domain) is None:
                return {"service": retry["service"], "reply": retry["reply"].strip()}
    return None


def clarify(question, context, model_id):
    data = _ask(CLARIFY_PROMPT, context, CLARIFY_SCHEMA,
                max_tokens=60, timeout=10, model_id=model_id)
    if data is None:
        return None
    text = data.get("reply")
    if not isinstance(text, str):
        return None
    text = text.strip()
    if not (2 <= len(text) <= 80) or "\n" in text or "\r" in text:
        return None
    if not re.search(r"[?？]", text):
        return None
    return text
