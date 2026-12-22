"""smolagents tools for a shared live library."""

import json
from smolagents import tool

from daily_simulator import DailySeatSimulator, END
from seat_options import FEATURES, OPPOSITES, describe
from seat_request import SeatRequest
from library_info import info_tools
from seat_simulator import Seat, SimulatorError

def clock(minute):
    return f"{minute // 60:02}:{minute % 60:02}"


def result(**values):
    return json.dumps(values, ensure_ascii=False)


def build_tools(seed, today, scenario="random", *, world=None, request=None):
    world = world or DailySeatSimulator(seed, scenario)
    request = request or SeatRequest("")
    request.generation = world.generation

    @tool
    def get_library_status(floor: int = 0, select_seat: bool = False) -> str:
        """查询实时楼层、在座人数、空位、容量。指定楼层时含分区统计。

        Args:
            floor: 楼层 1 至 5，全馆或比较各层填 0。
            select_seat: 查询后还需要挑选具体座位时填 true，单纯统计或查看座号时省略。
        """
        if request.selection.seat_id:
            request.find = select_seat is True and not request.read_only
        elif select_seat is True and not request.read_only:
            request.find = True
        state = world.snapshot()
        floors = []
        for level in state["floors"]:
            if floor and level["floor"] != floor:
                continue
            summary = {k: v for k, v in level.items() if k != "zones"}
            if floor or request.by_zone:
                summary["zones"] = [{k: v for k, v in z.items() if k not in ("seats", "columns")}
                                    for z in level["zones"]]
            floors.append(summary)
        if not floors or type(floor) is not int:
            return result(error="invalid_floor", message="图书馆只有一至五楼。")
        if request.selection.seat_id:
            for floor_data in state["floors"]:
                for zone in floor_data["zones"]:
                    for seat in zone["seats"]:
                        if seat["seat_id"] == request.selection.seat_id:
                            floors[0]["seat"] = {**describe(Seat(**seat)), "status": seat["status"], "zone": zone["name"]}
        return result(time=clock(state["minute"]), closed=state["minute"] >= END,
                      floor_count=state["floor_count"], floors=floors)

    @tool
    def find_seat_options(floor: int, count: int = 1, preview_only: bool = False,
                          required: str = "") -> str:
        """根据用户描述找候选座，直接描述所需座位默认进入分配流程。此工具只查候选。

        Args:
            floor: 选择楼层 1 至 5，用户未限定楼层时可用 0。
            count: 同行人数，未指定默认 1。
            preview_only: 仅在用户询问可用性、只想查询或推荐时填 true。直接提出座位条件填 false。
            required: 将用户的硬性条件归一化为逗号分隔的属性名。可选 window, aisle, cubicle, power, no_power, open, restroom, far_restroom, no_window, no_aisle。偏好、备选和仅一席需要的属性不填。
        """
        request.offers.clear()
        spec = request.selection
        if type(preview_only) is not bool or not isinstance(required, str):
            return result(error="invalid_arguments", message="请检查查询模式和属性格式。")
        request.find = True
        request.book = request.seat_intent and not request.read_only and (request.shorthand or not preview_only)
        if type(count) is not int or count < 1 or (request.count_explicit and count != spec.count):
            return result(error="wrong_count", message=f"请按用户人数 {spec.count} 重新查询。")
        spec.count = count
        names = {label: key for key, label in FEATURES.items()}
        keys = {names.get(item.strip(), item.strip()) for item in required.replace("，", ",").split(",") if item.strip()}
        if not request.shorthand and keys - FEATURES.keys():
            return result(error="unsupported_feature", message="无法确认该座位条件，请换一个条件。")
        # Model-inferred attributes may supplement explicit constraints, never
        # invert them or convert a preference into a hard requirement.
        explicit = spec.required | spec.preferred | spec.either | spec.at_least_one
        inferred = set() if request.shorthand else keys - explicit - {OPPOSITES[k] for k in explicit}
        required_keys = spec.required | inferred
        if any(OPPOSITES[k] in required_keys for k in required_keys):
            return result(error="invalid_arguments", message="座位条件相互矛盾，请确认需要的属性。")
        spec.required = required_keys
        try:
            version, minute, options = world.options(spec, floor)
        except SimulatorError as exc:
            return result(error=exc.code, message=str(exc))
        if version != request.generation:
            return result(error="reset", message="模拟器已重置，请重新查询。")
        for index, option in enumerate(options, 1):
            option["option"] = index
            request.offers[index] = option
        conditions = {"count": count, "adjacent": spec.adjacent, "zone": spec.zone,
                      "required": sorted(FEATURES[k] for k in spec.required),
                      "at_least_one": sorted(FEATURES[k] for k in spec.at_least_one),
                      "preferred": sorted(FEATURES[k] for k in spec.preferred)}
        if spec.either:
            conditions["either"] = sorted(FEATURES[key] for key in spec.either)
        extra = {}
        if not options and hasattr(world, "alternative") and request.book:
            try:
                alt = world.alternative(request, floor)
                if alt:
                    extra["alternative_floor"] = alt
            except SimulatorError as exc:
                return result(error=exc.code, message=str(exc))
        return result(time=clock(minute), floor=floor, mode="assign" if request.book else "preview",
                      conditions=conditions, options=options, **extra)

    def commit(option, change):
        if change != (request.management == "change"):
            return result(error="invalid_action", message="操作与本次请求不符。")
        if request.committed:
            return request.committed
        if not request.seat_intent or request.read_only or not request.book:
            return result(error="read_only", message="仅查询，不分配。")
        if type(option) is not int or option not in request.offers:
            return result(error="invalid_option", message="请使用上一步的候选组序号。")
        chosen = request.offers[option]
        try:
            ids = [s["id"] for s in chosen["seats"]]
            if hasattr(world, "commit_students"):
                old = (request.mine or {}).get("assignment_id")
                if change and not old:
                    return result(error="stale", message="请先查询原座位。")
                allocation = world.commit_students(request.student, request.token, ids, request.generation,
                                                   replace=old if change else None, selection=request.selection)
                minute = allocation["minute"]
            else:
                allocation = world.assign_exact(ids, request.generation)
                minute = allocation["snapshot"]["minute"]
        except SimulatorError as exc:
            request.offers.clear()
            return result(error=exc.code, message=str(exc))
        request.committed = result(time=clock(minute), old=allocation.get("old"),
                           assignment=allocation["assignment"], selected=chosen)
        return request.committed

    @tool
    def assign_seats(option: int) -> str:
        """从候选中选择一组，给已入馆学生分座。

        Args:
            option: 候选组序号 1、2 或 3，优先选最匹配的一组。
        """
        return commit(option, False)

    @tool
    def get_my_seats() -> str:
        """查询当前学生本次入馆的座位，换座或退座前先调用。"""
        try:
            info = world.personal(request.student, request.token)
            request.mine = {k: v for k, v in info.items() if k != "history"}
            if request.repeat and request.management == "change" and info["seat"]:
                request.selection = world.repeat_selection(info["assignment_id"])
                request.count_explicit = request.shorthand = True
            return result(**request.mine)
        except SimulatorError as exc:
            return result(error=exc.code, message=str(exc))

    @tool
    def change_seats(option: int) -> str:
        """以候选座位替换本人座位，失败则保留原位。

        Args:
            option: 本次查询返回的候选序号，优先选 1。
        """
        return commit(option, True)

    @tool
    def release_seats() -> str:
        """仅在明确退座时释放本人座位，保留在馆身份。"""
        if request.management != "release" or not (request.mine or {}).get("assignment_id"):
            return result(error="invalid_action", message="没有可退的本人座位。")
        try:
            request.released = world.release_mine(request.student, request.token,
                                                  request.mine["assignment_id"], request.generation)
            return result(**request.released)
        except SimulatorError as exc:
            return result(error=exc.code, message=str(exc))

    tools = [get_library_status, find_seat_options, assign_seats]
    if hasattr(world, "commit_students"):
        tools.extend([get_my_seats, change_seats, release_seats])
    return tools + info_tools(request)
