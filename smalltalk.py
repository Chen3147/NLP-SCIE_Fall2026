"""Conversational replies have no access to business tools or visit credentials.

Online replies are written by the model; the local keyword reader is only the
fallback for offline mode or a failed model call.
"""

import re

import intent
from dialogue import compact
from seat_request import FLOOR


WEATHER = re.compile(r"天气|阳光|太阳|下雨|下雪|晴天|阴天|刮风|气温|好热|好冷|好晒")
REQUEST = re.compile(
    r"查|帮我|给我|安排|选座|订座|换座|退座|分座|占座|预订|分配|预约|空位|空座|座位|连[坐座]|"
    r"位置|哪[里儿层楼]|在哪|还有|有没有|图书馆|饮水机|厕所|卫生间|服务台|借书|还书|找书|馆藏|"
    r"《|》|课程|讲义|教材|辅导书|练习|题目|复习|自习|计划|进度|入馆|离馆|出馆|报修|故障|坏了"
)
DEFAULTS = {
    "sun": "这样的天气，坐在窗边看会儿书应该挺舒服。",
    "weather": "这种天气，找个舒服的地方歇一歇也挺好。",
    "forecast": "我查不到实时天气和预报。",
    "tired": "辛苦了，先歇一会儿也好。",
    "happy": "听起来你今天心情不错！",
    "hello": "你好，我是知伴。",
    "thanks": "不客气，祝你学习顺利！",
    "decline": "好，那就先不查了。",
    "chat": "我在呢。",
}


def social_hint(question):
    """Offline fallback only. The online path asks the model instead."""
    text = compact(question)
    if re.fullmatch(r"(?:谢谢|谢啦|多谢|感谢|辛苦了)(?:你|啦|呀|啊|了|哦|哈)*", text):
        return "thanks"
    if re.fullmatch(r"(?:你好|您好|嗨|哈[啰喽]|hi|hello|在吗)[呀啊]*", text, re.I):
        return "hello"
    if REQUEST.search(text) or FLOOR.search(text):
        return None
    if WEATHER.search(text):
        if re.search(r"预报|几度|多少度|怎么样|如何|什么天气|会不会|要不要带伞|[吗么呢]$|[?？]", question):
            return "forecast"
        if re.search(r"不错|真好|很好|挺好|这么好|明媚|晴朗|好天气|好棒|好美|晒太阳", text):
            return "sun"
        return "weather"
    if re.search(r"好累|太累|有点累|累死|困死|好困|好烦|心情不好|压力好大", text):
        return "tired"
    if re.search(r"开心|好高兴|心情不错|心情真好", text):
        return "happy"
    return None


def _seat_offer(previous, feature=""):
    floor = FLOOR.search(previous.text) if previous and previous.kind == "seats" else None
    where = floor[0] if floor else "图书馆"
    display = f"要我帮你查查{where}{feature or '的'}空位吗？"
    query = f"{where}还有{feature}空位吗？"
    return display, query


def offer_for_service(service, previous):
    """Turn the model's service choice into one read-only, checkable offer."""
    if service == "图书馆空位":
        return _seat_offer(previous)
    if service == "靠窗空位":
        return _seat_offer(previous, "靠窗的")
    if service == "查书":
        books = previous.books if previous and previous.kind == "book" else ()
        if len(books) == 1:
            title, author = books[0]
            return f"要我帮你查查《{title}》在哪吗？", f"《{title}》{author}在哪？"
        return "想查哪本书？告诉我书名就行。", ""
    return "", ""


def offline(question, hint, previous):
    """The old keyword chat, kept as a deterministic fallback."""
    if not hint:
        return None
    ack = DEFAULTS.get(hint, "")
    source = "rules"
    if hint in {"thanks", "decline"}:
        return {"answer": ack, "offer": "", "display": "", "source": source}
    display, query = _seat_offer(previous, "靠窗的" if hint == "sun" else "")
    return {"answer": ack + display, "offer": query, "display": display, "source": source}


def chat(question, context, previous, model_id, *, domain, offer_reply):
    """Use the model for online replies. The caller handles fallback."""
    result = intent.chat(question, context, model_id, domain=domain, offer_reply=offer_reply)
    if result is None:
        return None
    service = result["service"]
    if offer_reply == "拒绝":
        service = "无"
    display, query = offer_for_service(service, previous)
    answer = result["reply"] + (display if display else "")
    return {"answer": answer, "offer": query, "display": display, "source": "model", "service": service}
