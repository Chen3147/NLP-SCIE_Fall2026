"""70 deterministic utterance checks. No model calls or scoring of LLM quality here."""
from pathlib import Path
import sys
import json
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from seat_request import SeatRequest
from campus_tools import build_tools
from student_library import StudentLibrary, STUDENTS

SINGLE = [
    ("二楼靠窗", 2, "window"), ("三楼过道", 3, "aisle"), ("四楼包间", 4, "cubicle"),
    ("二层有电源", 2, "power"), ("五楼开放座", 5, "open"), ("一楼无电源", 1, "no_power"),
    ("窗边 2F", 2, "window"), ("四楼，不靠窗", 4, "no_window"), ("3层隔板", 3, "cubicle"),
    ("1F过道", 1, "aisle"), ("二楼临窗", 2, "window"), ("三楼过道靠厕所", 3, "restroom"),
    ("4层不靠过道", 4, "no_aisle"), ("五层独立间", 5, "cubicle"), ("二楼插座", 2, "power"),
    ("3楼充电", 3, "power"), ("一楼窗台", 1, "window"), ("五楼单间", 5, "cubicle"),
    ("四楼走廊", 4, "aisle"), ("二楼远离卫生间", 2, "far_restroom"),
]
GROUP = [
    ("五楼3连坐", 5, 3), ("4层两连座", 4, 2), ("二楼五连座", 2, 5),
    ("三楼三个连座", 3, 3), ("一楼2连坐", 1, 2), ("4F 6连座", 4, 6),
    ("3楼4连坐", 3, 4), ("二层3人连座", 2, 3), ("一层两个人坐一起", 1, 2),
    ("5F 2人并排", 5, 2),
]
NO_WRITE = [
    "图书馆共有几层？", "五楼有多少人？", "二楼空位还有吗", "一楼能坐下几人", "哪层空座最多",
    "只查三楼过道", "三楼有隔间吗？", "推荐四楼包间", "查询五楼靠窗", "一层有几个插座",
    "只想看二楼窗边", "还有没有两个连座", "三楼是否有位", "靠窗的有哪些", "帮我看看哪里有空座",
    "哪里有厕所", "厕所怎么走", "三楼的卫生间在哪", "二楼饮水机在哪里", "我想吃饭",
    "今天天气怎么样", "二楼窗户坏了", "我走了", "不想换座", "不要退座",
    "请勿分配靠窗的座位", "先不安排三楼过道", "哪里有插座", "三楼过道报修", "怎么预约座位",
]
PERSONAL = [
    ("我的座位在哪","mine"), ("我坐哪来着","mine"), ("我订过位置了吗","mine"),
    ("换个靠窗的","change"), ("换一个","change"), ("换到三楼","change"),
    ("退座","release"), ("取消预约","release"), ("我准备离馆","exit"), ("我要出馆","exit"),
]


def check():
    student = next(iter(STUDENTS))
    for text, floor, feature in SINGLE:
        req = SeatRequest(text)
        assert req.floors == [floor] and feature in req.selection.required, text
        assert req.seat_intent and not req.read_only and req.selection.count == 1, text
    for text, floor, count in GROUP:
        req = SeatRequest(text)
        assert req.floors == [floor] and req.selection.count == count and req.selection.adjacent, text
        assert req.seat_intent and not req.read_only, text
    w = StudentLibrary()
    token = w.gate(student, student, "enter", "face")["tickets"][student]
    for text in NO_WRITE:
        req = SeatRequest(text, student, token)
        assert req.read_only and req.management not in ("change", "release"), text
        tools = {t.name:t for t in build_tools(1, None, world=w, request=req)}
        tools["find_seat_options"](floor=0)
        for name in ("assign_seats", "change_seats", "release_seats"):
            args = {} if name == "release_seats" else {"option":1}
            assert "error" in json.loads(tools[name](**args)), text
        assert not w.snapshot()["assignments"], text
    for text, expected in PERSONAL:
        assert SeatRequest(text).management == expected, text
    print(sum(map(len, (SINGLE,GROUP,NO_WRITE,PERSONAL))), "input checks passed")
    for f in range(1, 6):
        for marker in ("查查", "查", "只查", "查询", "看看", "推荐", "问下"):
            for word in ("座位", "座未", "座为", "做位", "坐位"):
                text = f"{f}楼{marker}{word}"
                req = SeatRequest(text, student, token)
                assert req.read_only and not req.find and marker in req.normalized, (text,req.normalized)
                tools = {t.name:t for t in build_tools(1, None, world=w, request=req)}
                req.book = True
                assert json.loads(tools["assign_seats"](option=1))["error"] == "read_only"
    print("175 additional query-boundary checks passed")


if __name__ == "__main__":
    check()
