"""Guardrails for explicit user constraints and permission to change seats."""

import re

from seat_options import Selection
from library_info import INQUIRY, book_fields, facility_name, normalize

DIGITS = dict(zip("零一二三四五六七八九", range(10)), 两=2)
NUM = r"(?:\d+|[一二两三四五六七八九十]{1,3})"
FEATURE_PATTERNS = {
    "no_power": r"无电源|没(?:有)?(?:电源|插座)|不带电源",
    "power": r"电源|插座|充电|插头|插上?电",
    "no_window": r"不靠窗|远离窗",
    "window": r"靠窗|窗边|临窗|窗旁|窗户|窗台",
    "far_restroom": r"(?:远离|不靠近|不要靠|远点离)(?:厕所|洗手间|卫生间)",
    "restroom": r"(?:靠近?|挨着|临近|近)(?:厕所|洗手间|卫生间)|(?:厕所|洗手间|卫生间)(?:旁边?|附近|边上)",
    "no_aisle": r"不靠过道|远离过道",
    "aisle": r"过道|走道|走廊",
    "cubicle": r"隔间|包间|独立间|单间|隔板",
    "open": r"开放[式座区]|不要隔间",
}
COUNT = re.compile(rf"({NUM})\s*(?:个|张|名|位)?\s*(?:人|同学|连[坐座]|座位|位置|空位|座|位子)")
READ_ONLY = re.compile(
    r"(?:不要|不用|别|无需|先不|暂不|不需要|请勿).{0,5}(?:分配|安排|订|预约|占|留|选座)|只(?:想)?(?:查|看|问|推荐)|仅查询"
    r"|已分配|分配了多少|分配情况|如何(?:分配|预约)|怎么(?:分配|预约)|能否预约|可以预约吗"
)
FLOOR = re.compile(rf"(?<!哪)({NUM})\s*(?:楼|层|[Ff])")
ZONES = {"外文": (3, "C"), "经济类阅览一区": (3, "A"), "经济类阅览二区": (3, "B"),
         "自然科学": (2, "A"), "综合类": (2, "B"), "政治法律": (2, "C"),
         "学习大厅": (1, "A"), "研讨": (1, "B"), "自修区": (4, "A"),
         "报刊": (4, "B"), "研修": (5, "A")}


def number(text):
    if text.isdecimal():
        return int(text)
    if "十" in text:
        tens, _, units = text.partition("十")
        return 10 * DIGITS.get(tens, 1) + DIGITS.get(units, 0)
    return DIGITS.get(text, -1)


FACILITY = re.compile(r"厕所|洗手间|卫生间|盥洗室|洗手間|WC", re.I)
DIRECTIONS = re.compile(r"哪里|哪儿|哪边|在哪|几楼|哪层|怎么走|路线|方向|位置在哪|怎么去|哪有")
SEAT_NOUN = re.compile(r"座位|空位|空座|有位|位子|连[坐座]|坐下|坐在|找座|选座|订座|留个?位|分座|安排|分配|预订|预约")
# Parse a whole shorthand utterance as a sequence of slots, in any order.
FEATURE_TOKEN = re.compile("|".join(FEATURE_PATTERNS.values()))
SEPARATORS = re.compile(r"[\s，、,。！+和的]+")


class SeatRequest:
    def __init__(self, question, student=None, token=None):
        self.student = student
        self.token = token
        self.conversation = None
        self.parse(question)

    def parse(self, question):
        self.original = question.strip()
        self.book_query = book_fields(self.original)
        self.return_book = bool(re.search(r"归还|还到|还书|在哪还|哪里还|去哪还|怎么还|^还|还在哪", self.original))
        self.record_id = None
        raw = question = self.normalized = self.original if self.book_query else normalize(self.original)
        self.offers = {}
        self.committed = None
        self.floors = list(dict.fromkeys(number(word) for word in FLOOR.findall(question)))
        # Query and prohibition markers override any later tool selection.
        self.read_only = bool(READ_ONLY.search(question) or re.search(
            r"推荐|查询|查一下|查查|^查|只看|看下|看看|剩几|多不多|还剩|有没|几座|余位|有没有|还有吗|几人|哪[一层个里儿边]|够不够|坐得下|能坐|有无(?!电源(?:都行|均可|都可以|不限))|是否|多少|几个|哪些|有.{0,16}[吗么]|不分配|只想知道",
            question.strip()
        ))
        self.book = False
        self.other = bool(re.search(r"其他楼|其它楼|别的楼|换一层|其他层|别的层|其他都|其他也|全馆都", question))
        self.selection = spec = Selection()
        seat = re.search(r"\d+F-[A-Z]\d+", question.upper())
        if seat:
            spec.seat_id = seat[0]
        match = COUNT.search(question) or re.search(rf"({NUM})(?:个|张|位|名)(?:都|靠|有|带|相邻|挨|独立|隔间|连在|窗|单|无|临)", question)
        self.count_explicit = bool(match or re.search(r"我俩|我们俩|双人|我和(?:同学|朋友|室友)", question))
        if match:
            spec.count = number(match[1])
        elif re.search(r"我俩|我们俩|双人|我和(?:同学|朋友|室友)", question):
            spec.count = 2
        spec.adjacent = bool(re.search(r"连座|连坐|相邻|挨着|坐在一起|坐一起|并排", question)
                             and not re.search(r"不用连|不必连|可以分开|不要求连", question))
        zone = re.search(r"([A-Z])\s*区", question.upper())
        if zone:
            spec.zone = zone[1]
        for name, (floor, code) in ZONES.items():
            if name in question:
                if not self.floors:
                    self.floors.append(floor)
                spec.zone = code if floor in self.floors else name
                break
        question = re.sub(r"有无电源(?:都行|均可|都可以|不限)|有没有电源都可以", "", question)
        question = re.sub(r"(?:不需要|无需|不用|不限|不要求)(?:有|带)?(?:电源|插座|靠窗|靠过道|隔间)", "", question)
        question = re.sub(r"优先(?=[一二三四五1-5][楼层])", "", question)
        for clause in re.split(r"[，。；,;！?？]", question):
            weight = spec.required
            single = False
            alternatives = bool(re.search(r"(靠窗|窗边).{0,4}或.{0,4}过道|过道.{0,4}或.{0,4}(靠窗|窗边)", clause))
            for token in re.finditer(r"最好|优先|尽量|希望|必须|一定|都要|需要|至少一个|其中一个|有一个|不要隔间|"
                                     + "|".join(FEATURE_PATTERNS.values()), clause):
                word = token[0]
                if word in ("最好", "优先", "尽量", "希望"):
                    weight = spec.preferred
                elif word in ("必须", "一定", "都要", "需要"):
                    weight = spec.required
                    single = False
                elif word in ("至少一个", "其中一个", "有一个"):
                    single = True
                else:
                    key = next(k for k, pattern in FEATURE_PATTERNS.items() if re.fullmatch(pattern, word))
                    if re.match(r"(?:都)?(?:无所谓|不限|不需要|都行|可有可无)", clause[token.end():]):
                        continue
                    if alternatives and key in ("window", "aisle") and weight is spec.required:
                        spec.either.add(key)
                    elif clause[token.end():].startswith("优先"):
                        spec.preferred.add(key)
                    elif single and weight is spec.required:
                        spec.at_least_one.add(key)
                    else:
                        weight.add(key)
        self.by_zone = bool(spec.zone or re.search("分区|区域|各区|每区", question))
        self.find = bool(spec.required or spec.either or spec.preferred or spec.at_least_one
                         or spec.adjacent or self.count_explicit and not re.search("够|坐得下|坐不下", question))

        # Only the original utterance can grant write access. Model-supplied
        # features, floor numbers and tool calls cannot promote an inquiry.
        attrs = spec.required | spec.either | spec.preferred | spec.at_least_one
        related = bool(SEAT_NOUN.search(raw) or spec.seat_id)
        routing = bool(DIRECTIONS.search(raw))
        self.facility = bool(FACILITY.search(raw) and not related and
                             (routing or not attrs or not attrs - {"restroom", "far_restroom"}
                              and not re.search("靠|近|远离|挨着", raw)))
        remainder = SEPARATORS.sub("", FEATURE_TOKEN.sub("", COUNT.sub("", FLOOR.sub("", raw))))
        self.shorthand = bool(not remainder and (attrs or spec.adjacent or self.count_explicit))
        self.non_seating = bool(
            (routing and not related and not re.search("空|座|坐|分区|楼层", raw))
            or re.search(r"报修|损坏|坏了|故障|坏掉|维修|投诉|丢了|遗失|打不开|不能用", raw)
        )
        self.seat_intent = bool(not self.facility and not self.non_seating and
                                (related or attrs or self.shorthand or (spec.adjacent and self.count_explicit)))
        compact = re.sub(r"[\s，,。！!]", "", raw)
        self.repeat = bool(re.fullmatch(r"(?:帮我|请|再|给我)*(?:换一个|换个|换一张|换座|换个位置|换个位子|换个座位|换个座)(?:吧)?", compact))
        change = bool(re.search(r"换(?:个|一|座|位|到|成|去|张|下|另)|改(?:成|到|去)", raw))
        change_target = bool(attrs or spec.seat_id or self.floors or self.repeat or re.search("换座|换位", raw))
        if change and change_target and not self.non_seating and not self.facility:
            self.seat_intent = True
        if re.search(r"别换|不换|不要换|不用换|怎么换|如何换|不要退|别退|不要取消|不想换", raw):
            self.read_only = True
        polite = bool(re.search(r"帮我|给我|替我|麻烦|请", raw) and related)
        if (routing or not self.seat_intent or
                (not polite and re.search(r"[？?吗呢么]\s*[。？?]?$", raw))):
            self.read_only = True

        self.management = None
        self.mine = None
        self.released = None
        if re.fullmatch(r"(?:我)?(?:要|想|准备|现在)?(?:离馆|出馆|离开图书馆|走了|走啦|要走了)", compact):
            self.management = "exit"
        elif re.fullmatch(r"(?:请|帮我|我要|我想|给我|请帮我|现在)*(?:退座|退坐|退掉座位|取消预约|取消选座|(?:释放|退掉|取消|归还)(?:我的|本人|当前|这个)?(?:座位|位子|位置|座))(?:吧|了)?", compact):
            self.management = "release"
        elif change and change_target and not (
                self.other or self.read_only or self.non_seating or self.facility or re.search("如果|满了|满座", raw)):
            self.management = "change"
            self.seat_intent = self.find = True
        elif re.search(r"我的(?:座|位置|位子|预约)|我(?:现在)?坐哪|我(?:的)?(?:订|选|分配)(?:过|的|了)|查我的|我有座|我在哪个座", raw):
            self.management = "mine"
        if self.management in ("mine", "exit", "release"):
            self.read_only = True

        # Floor + a generic seat noun is an order. Availability and questions stay read-only.
        generic = FLOOR.sub("", compact)
        if self.floors and generic in ("座位", "座", "位子", "位置", "座席", "个位子", "个座位"):
            self.seat_intent = self.shorthand = self.find = True
            self.read_only = False
        elif self.floors and re.fullmatch(r"(?:还有|有)?(?:空位|空座|余位|有位|有座)[？?]?",generic):
            self.read_only = True
        self.place = facility_name(raw)
        if self.book_query:
            self.place = None
            self.floors = []
        elif self.place == "卫生间" and not self.facility and not (routing and not related):
            self.place = None
        if self.place or self.book_query:
            self.read_only = True
            self.management = None
            self.seat_intent = self.shorthand = self.find = False
            self.selection = Selection()

        # Neither typo correction nor a model call can turn an inquiry into a write.
        if any(INQUIRY.search(s) or READ_ONLY.search(s) for s in (self.original, self.normalized)):
            self.read_only = True
            if self.management in ("release", "change"):
                self.management = None
