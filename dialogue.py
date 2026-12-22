"""Short-lived, read-only context for separate library questions."""
from __future__ import annotations
from collections import OrderedDict
from dataclasses import dataclass
import re
from threading import Lock
import time
import unicodedata

from seat_request import FLOOR, NUM, number, FEATURE_TOKEN
from library_info import LEVELS


class Dialogues:
    """One pending topic per browser conversation. No seat IDs or write grants."""
    def __init__(self, ttl=900, capacity=256):
        self.ttl = ttl
        self.capacity = capacity
        self._lock = Lock()
        self._items = OrderedDict()

    def begin(self, key, student, visit, generation):
        scope = (student, visit, generation)
        turn = Turn(scope, time.monotonic())
        if key:
            with self._lock:
                last = self._items.pop(key, None)
                if last and last.scope == scope and turn.started - last.started < self.ttl:
                    turn.previous = last.topic
                    turn.pending_query = last.pending_query
                    turn.pending_display = last.pending_display
                    turn.since = last.started
                    turn.last_question = last.last_question
                    turn.last_answer = last.last_answer
                    turn.last_domain = last.last_domain
                self._items[key] = turn
                if len(self._items) > self.capacity:
                    self._items.popitem(last=False)
        return turn


@dataclass
class Turn:
    scope: tuple
    started: float
    previous: Topic | None = None
    topic: Topic | None = None
    pending_query: str = ""
    pending_display: str = ""
    last_question: str = ""
    last_answer: str = ""
    last_domain: str = ""
    since: float = 0

    def aside(self):
        """Keep the last read topic without renewing its lifetime or any permissions."""
        self.topic = self.previous
        if self.previous:
            self.started = self.since

    def record(self, question, answer, domain):
        """What the next model call may read as conversation context."""
        self.last_question = question[:300]
        self.last_answer = answer[:600]
        self.last_domain = domain

    def make_offer(self, query="", display=""):
        self.pending_query = query
        self.pending_display = display

    def remember(self, agent):
        req = agent.request
        results = list(agent.query_cache.values())
        if not results or any(r.get("closed") or r.get("error") for r in results):
            return
        if req.management or req.selection.seat_id or req.committed or req.released:
            return
        if req.book_query:
            records = next((r["records"] for r in results if "records" in r), [])
            if records:
                self.topic = Topic("book", req.normalized,
                                   books=tuple((b["title"], b["author"]) for b in records))
        elif req.place:
            self.topic = Topic("place", req.normalized, facility=req.place)
        elif req.read_only and not req.other and len(req.floors) <= 1:
            # Remember only the inquiry, never an old availability count or a model response.
            if req.find and not any("options" in r for r in results):
                return
            self.topic = Topic("seats", req.normalized)


SHORT_FLOOR = re.compile(rf"(?:那|那么|再|看看|那看看|换成|换到|改成)?({NUM})(?:楼|层|[Ff])(?:的)?(?:呢|吗|怎么样|如何|还有吗|有没有)?")
SHORT_FEATURE = re.compile(rf"(?:那|还有)?((?:{FEATURE_TOKEN.pattern})|{NUM}连[座坐])(?:的|的座位)?(?:呢|吗|还有吗|有没有)")
CLARIFY = "你想查这一层的空位还是设施？可以问“二楼还有多少空位”或“二楼饮水机在哪”。"
ACCEPT = re.compile(r"(?:好[啊呀的哇吧]?|行[啊呀吧]?|可以[呀啊]?|要|嗯嗯?|帮我查(?:一下|查)?|查一下|看看|那就查一下)")
DECLINE = re.compile(r"(?:不用了?|不要了?|算了|不必了?|先不用)(?:谢谢)?")


def compact(text):
    return re.sub(r"[\s，,。？！?!]", "", unicodedata.normalize("NFKC", text))


@dataclass(frozen=True)
class Topic:
    kind: str
    text: str = ""
    books: tuple = ()
    facility: str = ""

    def describe(self):
        if self.kind == "book":
            if self.text:
                return self.text
            if self.books:
                return "查找书目：" + "、".join(f"《{title}》{author}" for title, author in self.books)
            return "查找书目"
        if self.kind == "place":
            return self.text or (self.facility + "在哪里？")
        return self.text

    def resolve(self, question):
        """Expand omissions for validation and offline mode, without choosing a tool."""
        short = compact(question)
        floor = SHORT_FLOOR.fullmatch(short)
        if floor and self.kind != "book":
            n = number(floor[1])
            label = LEVELS[n] if 1 <= n < len(LEVELS) else f"{n}楼"
            if self.kind == "place":
                return label + self.facility + "在哪里？"
            if FLOOR.search(self.text):
                return FLOOR.sub(label, self.text)
            return label + self.text.replace("全馆", "")
        if self.kind == "seats":
            old = FLOOR.search(self.text)
            level = old[0] if old else ""
            feature = SHORT_FEATURE.fullmatch(short)
            if feature:
                return f"{level}有{feature[1]}的空座吗？"
            if re.fullmatch(r"(?:那|再)?(?:有多少人|在座人数|总容量|各分区|还有多少空位|还剩多少|还有几个)(?:呢|吗)?", short):
                return f"只查{level}座位，{short}？"
        if self.kind == "book":
            choice = re.fullmatch(rf"(?:那|要|选|就)?第({NUM})(?:个|本|种|版)(?:呢|吧|在哪)?", short)
            for i, (title, author) in enumerate(self.books, 1):
                if (choice and number(choice[1]) == i or
                        any(short in (name, name+"的", name+"写的", name+"那本") for name in author.split("、"))):
                    return f"《{title}》{author}在哪？"
            if len(self.books) == 1 and re.fullmatch("那?(?:这本书|它)?(?:在哪里还|在哪还|去哪还|怎么还|在哪取|去哪借)(?:呢)?", short):
                title, author = self.books[0]
                return f"《{title}》{author}" + ("去哪还" if "还" in short else "在哪")
        return None
