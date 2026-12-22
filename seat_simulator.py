"""Thread-safe synthetic library data and seat assignment."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from random import Random
from threading import RLock
from uuid import uuid4

LAYOUT_PATH = Path(__file__).resolve().parent / "data" / "library_seats.json"
SCENARIOS = {"available": "三楼初始有空位", "full": "三楼初始满座", "random": "随机初始场景"}


class SimulatorError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass
class Seat:
    seat_id: str
    floor: int
    zone: str
    row: int
    column: int
    status: str = "occupied"
    window: bool = False
    aisle: bool = False
    cubicle: bool = False
    power: bool = False
    restroom: bool = False


@dataclass
class Assignment:
    assignment_id: str
    seat_ids: list[str]
    adjacent: bool
    status: str = "assigned"
    student: str = ""
    since: int = 0


def counts(seats):
    return {
        "capacity": len(seats),
        "available": sum(seat.status == "available" for seat in seats),
        "occupied": sum(seat.status == "occupied" for seat in seats),
        "assigned": sum(seat.status == "assigned" for seat in seats),
    }


class SeatSimulator:
    """A seeded scenario with live, in-memory state."""

    def __init__(self, seed: int = 42, scenario: str = "available", *, layout_path=LAYOUT_PATH, empty=False):
        if scenario not in SCENARIOS:
            raise ValueError("Unknown library scenario")
        self.seed = seed
        self.scenario = scenario
        self._lock = RLock()
        self._config = json.loads(layout_path.read_text(encoding="utf-8"))
        self._empty = empty
        self.reset()

    def reset(self):
        with self._lock:
            self._reset()
            return self._snapshot()

    def _reset(self):
        self.generation = uuid4().hex
        totals = Random(self.seed)
        positions = Random(self.seed)
        self._traffic = Random(f"traffic:{self.seed}")
        self._seats = {}
        self._zones = {}
        self._assignments = {}
        for floor_config in self._config["floors"]:
            floor = floor_config["floor"]
            capacity = floor_config["capacity"]
            floor_seats = []
            for zone in floor_config["zones"]:
                code = zone["code"]
                columns = zone["columns"]
                seat_count = zone["capacity"] if "capacity" in zone else zone["rows"] * columns
                self._zones[(floor, code)] = zone
                for number in range(seat_count):
                    row, column = divmod(number, columns)
                    seat = Seat(f"{floor}F-{code}{number + 1:02d}", floor, code, row + 1, column + 1)
                    # Two blocks separated by a central aisle. Window seats face the outer wall.
                    seat.window = column in (0, columns - 1)
                    seat.aisle = column in (columns // 2 - 1, columns // 2)
                    # Restrooms are next to the entrance at the head of the central aisle.
                    seat.restroom = row < 2 and columns // 2 - 2 <= column <= columns // 2 + 1
                    seat.cubicle = row % 4 == 2
                    seat.power = row % 3 != 1 or column % 2 == 0
                    self._seats[seat.seat_id] = seat
                    floor_seats.append(seat)
            if len(floor_seats) != capacity:
                raise ValueError(f"Floor {floor}: seat layout and capacity differ")
            if self._empty:
                free_count = capacity
            else:
                variation = floor_config["variation"]
                free_count = floor_config["typical_available"] + totals.randint(-variation, variation)
                free_count = max(0, min(capacity, free_count))
                if floor == 3 and self.scenario != "random":
                    free_count = self._config["demo_floor_3"][self.scenario]
            for seat in positions.sample(floor_seats, free_count):
                seat.status = "available"

    def _snapshot(self):
        floor_results = []
        for entry in self._config["floors"]:
            floor = entry["floor"]
            floor_seats = [seat for seat in self._seats.values() if seat.floor == floor]
            zone_results = []
            for zone in entry["zones"]:
                seats = [seat for seat in floor_seats if seat.zone == zone["code"]]
                zone_results.append({**zone, **counts(seats), "seats": [asdict(seat) for seat in seats]})
            metadata = {key: entry[key] for key in ("name", "basis") if key in entry}
            floor_results.append({"floor": floor, **metadata, **counts(floor_seats), "zones": zone_results})
        return {
            "simulated": True,
            "generation": self.generation,
            "scenario": self.scenario,
            "seed": self.seed,
            **counts(list(self._seats.values())),
            "floor_count": len(floor_results),
            "floors": floor_results,
            "assignments": [asdict(item) for item in self._assignments.values()],
        }

    def snapshot(self):
        with self._lock:
            return self._snapshot()

    def get_seat(self, seat_id: str):
        with self._lock:
            return asdict(self._get_seat(seat_id))

    def _get_seat(self, seat_id):
        if not isinstance(seat_id, str):
            raise SimulatorError("invalid_seat", "座位编号必须是文本。")
        seat = self._seats.get(seat_id.strip().upper())
        if seat is None:
            raise SimulatorError("unknown_seat", "没有找到该座位编号。", 404)
        return seat

    def _zone_candidates(self, floor, zone):
        matching = [
            (level, code) for level, code in self._zones
            if (floor is None or level == floor) and (zone is None or code == zone)
        ]
        if not matching:
            raise SimulatorError("invalid_location", "楼层或分区不存在。")
        groups = [
            [seat for seat in self._seats.values()
             if (seat.floor, seat.zone) == key and seat.status == "available"]
            for key in matching
        ]
        return sorted(groups, key=len, reverse=True)

    def assign(self, count=1, floor=None, zone=None, seat_id=None):
        if type(count) is not int or count < 1:
            raise SimulatorError("invalid_count", "分配人数必须是正整数。")
        if floor is not None and type(floor) is not int:
            raise SimulatorError("invalid_floor", "楼层必须是整数。")
        if zone is not None:
            if not isinstance(zone, str):
                raise SimulatorError("invalid_zone", "分区必须使用分区编号。")
            zone = zone.strip().upper()
        with self._lock:
            if seat_id is not None:
                seat = self._get_seat(seat_id)
                if count != 1 or floor not in (None, seat.floor) or zone not in (None, seat.zone):
                    raise SimulatorError("seat_mismatch", "指定座位时只能分配一人，且楼层和分区须与座位一致。")
                if seat.status != "available":
                    raise SimulatorError("seat_unavailable", "该座位当前不可分配。", 409)
                chosen, adjacent = [seat], True
            else:
                groups = [group for group in self._zone_candidates(floor, zone) if len(group) >= count]
                if not groups:
                    raise SimulatorError("insufficient_seats", "指定范围内没有一个分区能容纳这么多人。", 409)
                chosen = next(
                    (group[start:start + count] for group in groups for start in range(len(group) - count + 1)
                     if self._adjacent(group[start:start + count])),
                    None,
                )
                if chosen is None:
                    chosen = groups[0][:count]
            return self._commit(chosen)

    def _adjacent(self, seats):
        first, last = seats[0], seats[-1]
        middle = self._zones[first.floor, first.zone]["columns"] // 2
        return (first.row == last.row and last.column - first.column == len(seats) - 1
                and not first.column <= middle < last.column)

    def _commit(self, chosen):
        assignment_id = uuid4().hex[:12]
        assignment = Assignment(assignment_id, [seat.seat_id for seat in chosen], self._adjacent(chosen))
        for seat in chosen:
            seat.status = "assigned"
        self._assignments[assignment_id] = assignment
        return {"assignment": asdict(assignment), "snapshot": self._snapshot()}

    def update_assignment(self, assignment_id: str, action: str):
        if not isinstance(assignment_id, str):
            raise SimulatorError("invalid_assignment", "分配编号必须是文本。")
        with self._lock:
            assignment = self._assignments.get(assignment_id)
            if assignment is None:
                raise SimulatorError("unknown_assignment", "该分配记录已不存在。", 404)
            if action == "check_in":
                if assignment.status != "assigned":
                    raise SimulatorError("already_checked_in", "该组座位已经签到。", 409)
                assignment.status = "occupied"
                new_status = "occupied"
            elif action == "release":
                del self._assignments[assignment_id]
                new_status = "available"
            else:
                raise SimulatorError("invalid_action", "不支持该操作。")
            for seat_id in assignment.seat_ids:
                self._seats[seat_id].status = new_status
            return self._snapshot()

    def simulate_traffic(self, floor: int):
        if type(floor) is not int:
            raise SimulatorError("invalid_floor", "楼层必须是整数。")
        with self._lock:
            if not any(level == floor for level, _ in self._zones):
                raise SimulatorError("invalid_floor", "楼层不存在。")
            protected = {seat_id for item in self._assignments.values() for seat_id in item.seat_ids}
            candidates = [
                seat for seat in self._seats.values()
                if seat.floor == floor and seat.seat_id not in protected
            ]
            if not candidates:
                raise SimulatorError("no_traffic", "当前楼层的座位都已分配给模拟用户。", 409)
            seat = self._traffic.choice(candidates)
            arriving = seat.status == "available"
            seat.status = "occupied" if arriving else "available"
            return {
                "event": {"type": "arrival" if arriving else "departure", "seat_id": seat.seat_id},
                "snapshot": self._snapshot(),
            }
