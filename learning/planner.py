"""Read live library state to plan one visit. An offer is never a reservation."""
import re
from collections import Counter
from secrets import token_hex

from daily_simulator import END
from seat_options import describe, features, FEATURES
from seat_request import SeatRequest, number
from seat_simulator import SimulatorError
from .courses import SHELVES, COURSES


def duration(text):
    if "半小时" in text and "个半小时" not in text:
        return 30
    text = text.replace("半个小时","30分钟")
    match = re.search(r"(\d+|[一二两三四五六七八九十]+)\s*个?(半)?\s*(小时|分钟|钟头)",text)
    if not match:
        return 60
    amount, half, unit = match.groups()
    value = number(amount) * (1 if unit=="分钟" else 60) + (30 if half else 0)
    if not 5 <= value <= 360:
        raise ValueError("单次计划支持 5 至 360 分钟，请调整时长。")
    return value


def nearby(world, student, token, texts, preferences, books):
    # Course names may also be titles. Parse the seating part with the original constraints.
    req = SeatRequest("座位 " + re.sub("不要(?:有|带)?(?:电源|插座)", "无电源", texts))
    spec = req.selection
    targets = [b for b in books[:2] if b["available"] and b["shelf"] in SHELVES]
    if not targets:
        targets = [b for b in books[2:] if b["available"] and b["shelf"] in SHELVES]
    def distance(seat, book):
        if seat.floor != book["floor"]:
            return 60 + 20*abs(seat.floor-book["floor"])
        if seat.zone != book["zone"]:
            return 35
        r,c = SHELVES[book["shelf"]]
        return abs(seat.row-r) + abs(seat.column-c)

    with world._lock:
        base = dict(generation=world.generation, seat=None, required=[FEATURES[t] for t in sorted(spec.required)])
        if world.minute >= END:
            return dict(**base, reason="图书馆已闭馆，可以在线自习。")
        try:
            mine = world.personal(student,token)
        except SimulatorError:
            mine = None
        if mine and mine["seat"]:
            return dict(generation=world.generation, seat=mine["seat"], keep=True,
                        reason="保留当前座位。需要换座时可以直接告诉我。")
        if spec.count != 1:
            return dict(**base,reason="多人选座请先同行入馆并申请连座，然后用已有座位自习。")
        seats = list(world._seats.values())
        busy = Counter((s.floor,s.zone,s.row) for s in seats if s.status!="available")
        def score(s):
            # The practice book carries more weight than a one-time reference.
            weight = lambda b: 2 if b["role"]=="辅导书" else 1
            dist = sum(weight(b)*distance(s,b) for b in targets)/max(1,sum(map(weight,targets)))
            guide = next((b for b in targets if b["role"]=="辅导书"),None)
            closest = distance(s, guide) if guide and "最近" in texts and "辅导书" in texts else 0
            return (closest, dist - 3*len(features(s)&set(preferences)) - 6*len(features(s)&spec.preferred)
                    + busy[s.floor,s.zone,s.row]*.15, s.seat_id)
        pool = [s for s in seats if s.status=="available" and (not req.floors or s.floor in req.floors)
                and (not spec.zone or s.zone==spec.zone) and spec.required <= features(s)
                and (not spec.either or spec.either & features(s))
                and (not spec.seat_id or s.seat_id==spec.seat_id)]
        if not pool:
            return dict(**base,reason="暂时没有满足要求的空位。可调整条件或先在线自习。")
        chosen = min(pool,key=score)
        zone = world._zones[chosen.floor,chosen.zone]["name"]
        same = [b for b in targets if (b["floor"],b["zone"])==(chosen.floor,chosen.zone)]
        reason = "、".join(b["role"] for b in same)+"与座位在同一区域" if same else (
            "优先满足你的选座条件，座位与书架不在同区" if targets else "相关图书暂无在架副本")
        return dict(generation=world.generation, seat=describe(chosen), zone=zone,
                    nearby=[{"book":b["title"],"shelf":b["shelf"],"grid_distance":distance(chosen,b)}
                            for b in same],
                    reason=reason+"，已结合空位、座位偏好和人流推荐。")


def plan_for(cid, state, topic, minutes, books, offer):
    weak = topic in state["weak"]
    reading = max(1,round(minutes*(.3 if weak else .4)))
    practice = max(1,round(minutes*(.5 if weak else .4)))
    reason = ("上次作答仍需加强" if topic in state["weak"] else
              "接着上次学习" if topic==state["last"] else "本次学习重点")
    return dict(id=token_hex(12),course=cid,name=COURSES[cid]["name"],topic=topic,minutes=minutes,
                books=books,offer=offer, reason=reason,
                stages=[dict(label=("回顾错题与讲义" if weak else "读讲义，理解"+topic),minutes=reading),
                        dict(label=("重练"+topic if weak else "完成专项练习"),minutes=practice),
                        dict(label="回顾错题与总结",minutes=minutes-reading-practice)])
