"""Exercise seat allocation and live Agent decisions on isolated simulated days."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from daily_simulator import DailySeatSimulator
from run_agent import DEFAULT_MODEL, QUESTION
from campus_tools import build_tools
from seat_request import SeatRequest
from seat_options import Selection
from seat_simulator import SimulatorError
from web_server import agent_events


def check_world():
    world = DailySeatSimulator(scenario="available")
    state = world.snapshot()
    assert [f["capacity"] for f in state["floors"]] == [80, 454, 661, 564, 50]
    assert sum(len(f["zones"]) for f in state["floors"]) == 11
    generation, _, options = world.options(Selection(count=2, adjacent=True, required={"power"}), 3)
    assert options
    for group in options:
        assert [s["id"] for s in group["seats"]] != ["3F-A08", "3F-A09"]
    ids = [s["id"] for s in options[0]["seats"]]

    def commit(_):
        try:
            return world.assign_exact(ids, generation)["assignment"]
        except SimulatorError as exc:
            assert exc.code == "seat_unavailable"
            return None

    with ThreadPoolExecutor(4) as workers:
        winners = [result for result in workers.map(commit, range(4)) if result]
    assert len(winners) == 1
    world.advance()
    assert all(world.get_seat(value)["status"] == "assigned" for value in ids)
    world.update_assignment(winners[0]["assignment_id"], "release")
    world.reset()
    try:
        world.assign_exact(ids, generation)
    except SimulatorError as exc:
        assert exc.code == "reset"
    else:
        raise AssertionError("Stale candidate accepted")
    world.assign(seat_id=ids[1])
    try:
        world.assign_exact(ids, world.generation)
    except SimulatorError as exc:
        assert exc.code == "seat_unavailable"
        assert world.get_seat(ids[0])["status"] == "available"
    else:
        raise AssertionError("Partial conflict accepted")
    world = DailySeatSimulator()
    while world.advance():
        pass
    state = world.snapshot()
    assert len(state["history"]) == 169 and state["occupied"] == state["assigned"] == 0
    try:
        world.assign_exact(ids, world.generation)
    except SimulatorError as exc:
        assert exc.code == "closed"
    else:
        raise AssertionError("Closed allocation accepted")


def check_intent():
    world = DailySeatSimulator()
    for text in ("哪儿有洗手间", "2F卫生间在哪", "一楼窗户坏了", "四楼过道怎么走",
                 "我要喝水", "三楼哪里能接水", "三楼靠窗还有吗", "只查二楼包间"):
        request = SeatRequest(text)
        assert request.read_only, text
        _, find, assign, *_ = build_tools(1, None, world=world, request=request)
        # Even a plausible but irrelevant model argument must not authorize a write.
        find(floor=0, required="restroom", preview_only=False)
        request.book = True
        assert json.loads(assign(option=1))["error"] == "read_only", text
    assert not world.snapshot()["assignments"]
    for floor in range(1, 6):
        for token in ("3连坐", "三连座", "三个连座"):
            request = SeatRequest(f"{floor}F {token}")
            assert request.shorthand and not request.read_only
            assert request.selection.count == 3 and request.selection.adjacent


def check_agent():
    cases = [
        ("available", QUESTION, ["三楼", "有电源", "靠窗"], 2),
        ("full", QUESTION, ["满座", "四楼", "有电源"], 2),
        ("available", "图书馆共有几层？", ["层"], 0),
        ("available", "图书馆有花吗？", ["范围"], 0),
        ("available", "帮我查三楼各分区有多少人在座？", ["经济类阅览一区", "外文阅览区", "在座"], 0),
        ("available", "只查四楼靠过道、有电源的隔间", ["靠过道", "有电源", "隔间", "仅查询"], 0),
        ("available", "帮我在三楼安排两个连座，两个都必须靠窗。", ["没有符合条件"], 0),
        ("available", "帮我在三楼分配一个无电源的座位。", ["无电源", "已分配"], 1),
        ("available", "3F-A01 有电源吗？", ["3F-A01", "有电源", "空闲"], 0),
        ("full", "帮我在三楼安排一个座位，只要三楼。", ["满座", "没有符合条件"], 0),
    ]
    cases.extend([
        ("random", "哪里有厕所", ["卫生间", "中央过道"], 0),
        ("random", "洗手间在几楼？", ["卫生间"], 0),
        ("random", "二楼饮水机在哪里", ["二楼", "饮水机", "电梯"], 0),
        ("random", "二楼靠窗", ["二楼", "靠窗"], 1),
        ("random", "三楼过道", ["三楼", "靠过道"], 1),
        ("random", "四楼包间", ["四楼", "隔间"], 1),
        ("random", "五楼3连坐", ["五楼", "连座"], 3),
        ("random", "3F 两连座", ["三楼", "连座"], 2),
        ("random", "四楼包间还有吗", ["仅查询"], 0),
        ("random", "五层临窗的独立间", ["已分配", "靠窗", "隔间"], 1),
        ("random", "二层，走道边，能充电就好", ["已分配", "靠过道", "有电源"], 1),
        ("random", "三楼过道靠厕所", ["已分配", "靠过道", "近卫生间"], 1),
        ("random", "三楼过道靠厕所有空位吗？", ["仅查询"], 0),
        ("random", "二楼，能给笔记本插上电就好", ["已分配", "二楼", "有电源"], 1),
        ("random", "能帮我安排一个靠窗的座位吗？", ["已分配", "靠窗"], 1),
        ("random", "推荐一个靠窗的座位，不要分配", ["仅查询", "靠窗"], 0),
    ])
    failed = []
    for scenario, question, words, count in cases:
        world = DailySeatSimulator(scenario=scenario)
        events = list(agent_events(question, scenario, DEFAULT_MODEL, world))
        calls = [e["name"] for e in events if e["type"] == "call"]
        rounds = sum(e["type"] == "step" for e in events)
        answer = events[-1]["answer"]
        state = world.snapshot()
        passed = (not events[-1]["limited"] and rounds <= 5 and state["assigned"] == count
                  and all(word in answer for word in words))
        if count:
            passed &= calls.count("assign_seats") == 1
            passed &= all(seat in answer for item in state["assignments"] for seat in item["seat_ids"])
        else:
            passed &= "assign_seats" not in calls
        if count > 1 and state["assignments"]:
            passed &= state["assignments"][0]["adjacent"]
        if question == QUESTION and state["assignments"]:
            pair = state["assignments"][0]
            assert pair["adjacent"] and all(world.get_seat(i)["power"] for i in pair["seat_ids"])
            assert any(world.get_seat(i)["window"] for i in pair["seat_ids"])
            passed &= 3 <= rounds <= 5
        print(json.dumps(dict(passed=passed, question=question, scenario=scenario, rounds=rounds,
                              calls=calls, answer=answer), ensure_ascii=False), flush=True)
        if not passed:
            failed.append(question)
    assert not failed, failed


if __name__ == "__main__":
    check_world()
    check_intent()
    check_agent()
