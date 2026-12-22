"""One simulated operating day for a five-floor library."""

from copy import deepcopy
from datetime import date
from math import sqrt
from uuid import uuid4

from seat_simulator import LAYOUT_PATH, SeatSimulator, SimulatorError

SIMULATION_DATE = date(2026, 11, 1)
START = 8 * 60
END = 22 * 60
STEP = 5
WEEKEND = [
    (480, 0), (570, .34), (645, .67), (690, .72), (740, .48), (790, .56),
    (865, .78), (990, .83), (1040, .73), (1100, .53), (1150, .67),
    (1210, .76), (1270, .48), (1320, 0),
]
# Synthetic class-time dips for the weekday model. November 1 uses WEEKEND.
WEEKDAY = [
    (480, 0), (505, .33), (560, .22), (630, .52), (700, .68), (740, .45),
    (795, .61), (875, .52), (985, .86), (1100, .57), (1210, .82),
    (1270, .52), (1320, 0),
]


def phase_name(minute, weekend):
    if minute >= END:
        return "闭馆"
    if 690 <= minute < 790:
        return "午餐时段"
    if 1040 <= minute < 1150:
        return "晚餐时段"
    if not weekend and (510 <= minute < 600 or 810 <= minute < 900):
        return "工作日上课时段"
    if minute < 600:
        return "早间入馆"
    if minute >= 1260:
        return "闭馆前离馆"
    return "周末自习" if weekend else "工作日自习"


def occupancy_target(minute, weekend):
    profile = WEEKEND if weekend else WEEKDAY
    for (start, low), (end, high) in zip(profile, profile[1:]):
        if start <= minute <= end:
            return low + (high - low) * (minute - start) / (end - start)
    return 0


class DailySeatSimulator(SeatSimulator):
    def __init__(self, seed=20261101, scenario="random"):
        self.weekend = SIMULATION_DATE.weekday() >= 5
        super().__init__(seed, scenario, layout_path=LAYOUT_PATH.with_name("simulation_library.json"), empty=True)

    def _reset(self):
        self._actions = {}
        super()._reset()
        self.minute = START
        self._history = [self._sample(0, 0, 0)]
        if self.scenario != "random":
            while self.minute < 630:
                self.advance()
            # Paused demonstration snapshots. Playback then resumes normal traffic.
            third = [seat for seat in self._seats.values() if seat.floor == 3]
            # Include powered pairs, cubicles and aisle seats across all three zones.
            demo_seats = {"3F-A01", "3F-A02", "3F-A08", "3F-A09",
                          "3F-B31", "3F-B32", "3F-B22", "3F-B23",
                          "3F-C16", "3F-C17", "3F-C18", "3F-C40"}
            for seat in third:
                free = self.scenario == "available" and seat.seat_id in demo_seats
                seat.status = "available" if free else "occupied"
            sample = self._history[-1]
            delta = self._sample(0, 0, 0)["occupied"] - sample["occupied"]
            self._history[-1] = self._sample(sample["in"] + max(delta, 0),
                                             sample["out"] + max(-delta, 0), sample["moves"])

    def seek(self, minute):
        """Rewind by replaying the seeded day and the user's timestamped actions."""
        if (self.scenario != "random" or type(minute) is not int
                or not START <= minute <= END or minute % STEP):
            raise SimulatorError("invalid_time", "请选择 08:00 至 22:00 之间的五分钟刻度。")
        with self._lock:
            if minute != self.minute:
                self.generation = uuid4().hex
            if minute < self.minute:
                actions = self._actions
                self._reset()
                self._actions = actions
                self._replay_actions()
            while self.minute < minute:
                self.advance()
            return self._snapshot()

    def _record(self, assignment):
        self._actions.setdefault(self.minute, []).append(deepcopy(assignment))
        self._history[-1]["occupied"] = sum(s.status == "occupied" for s in self._seats.values())

    def _commit(self, chosen):
        ids = {s.seat_id for s in chosen}
        for minute, actions in self._actions.items():
            if minute > self.minute and any(a.status == "assigned" and ids.intersection(a.seat_ids) for a in actions):
                raise SimulatorError("future_conflict", "座位在稍后的时间已有分配记录，请换座。", 409)
        result = super()._commit(chosen)
        self._record(self._assignments[result["assignment"]["assignment_id"]])
        return result

    def update_assignment(self, assignment_id, action):
        with self._lock:
            assignment = self._assignments.get(assignment_id) if isinstance(assignment_id, str) else None
            super().update_assignment(assignment_id, action)
            if action == "release":
                assignment.status = "released"
            self._record(assignment)
            return self._snapshot()

    def _replay_actions(self):
        for event in self._actions.get(self.minute, []):
            if event.status == "assigned" or (event.student and event.status == "occupied"):
                self._assignments[event.assignment_id] = deepcopy(event)
            elif event.assignment_id not in self._assignments:
                continue
            elif event.status == "released":
                del self._assignments[event.assignment_id]
            else:
                self._assignments[event.assignment_id].status = event.status
            for seat_id in event.seat_ids:
                self._seats[seat_id].status = "available" if event.status == "released" else event.status
        self._history[-1]["occupied"] = sum(s.status == "occupied" for s in self._seats.values())

    def _sample(self, arrivals, departures, moves):
        return {
            "minute": self.minute,
            "occupied": sum(seat.status == "occupied" for seat in self._seats.values()),
            "in": arrivals, "out": departures, "moves": moves,
            "phase": phase_name(self.minute, self.weekend),
        }

    def _snapshot(self):
        snapshot = super()._snapshot()
        snapshot.update(
            name=self._config["name"], date=SIMULATION_DATE.isoformat(),
            weekend=self.weekend, minute=self.minute, start=START, end=END,
            phase=phase_name(self.minute, self.weekend), history=[sample.copy() for sample in self._history],
        )
        return snapshot

    def _draw_count(self, mean):
        return max(0, round(self._traffic.gauss(mean, sqrt(mean)))) if mean > 0 else 0

    def assign(self, count=1, floor=None, zone=None, seat_id=None):
        with self._lock:
            if self.minute >= END:
                raise SimulatorError("closed", "模拟图书馆已经闭馆。", 409)
            return super().assign(count, floor, zone, seat_id)

    def options(self, selection, floor):
        with self._lock:
            if self.minute >= END:
                raise SimulatorError("closed", "模拟图书馆已经闭馆。", 409)
            return self.generation, self.minute, selection.candidates(self, floor)

    def assign_exact(self, seat_ids, generation):
        with self._lock:
            if self.generation != generation:
                raise SimulatorError("reset", "模拟器已重置，请重新查询。", 409)
            if self.minute >= END:
                raise SimulatorError("closed", "模拟图书馆已经闭馆。", 409)
            seats = [self._get_seat(value) for value in seat_ids]
            if not seats or len({s.seat_id for s in seats}) != len(seats) or len({(s.floor, s.zone) for s in seats}) != 1:
                raise SimulatorError("invalid_group", "请提供同一区域的有效座位。")
            if any(s.status != "available" for s in seats):
                raise SimulatorError("seat_unavailable", "候选座位已被占用，请重新选座。", 409)
            seats.sort(key=lambda s: (s.row, s.column))
            return self._commit(seats)

    def advance(self):
        """Advance five simulated minutes, returning whether the day continues."""
        with self._lock:
            if self.minute >= END:
                return False
            previous = self.minute
            self.minute += STEP
            if self.minute >= END:
                departures = sum(seat.status == "occupied" for seat in self._seats.values())
                for seat in self._seats.values():
                    seat.status = "available"
                self._assignments.clear()
                self._history.append(self._sample(0, departures, 0))
                return False

            protected = {seat_id for assignment in self._assignments.values() for seat_id in assignment.seat_ids}
            occupied = [seat for seat in self._seats.values() if seat.status == "occupied" and seat.seat_id not in protected]
            free = [seat for seat in self._seats.values() if seat.status == "available"]
            capacity = len(self._seats) - len(protected)
            desired = occupancy_target(self.minute, self.weekend) * capacity
            prior = occupancy_target(previous, self.weekend) * capacity
            change = desired - prior + .22 * (desired - len(occupied))
            turnover = 2 + .009 * len(occupied)
            departures = self._traffic.sample(occupied, min(len(occupied), self._draw_count(turnover + max(0, -change))))
            for seat in departures:
                seat.status = "available"
            free.extend(departures)
            arrivals = self._traffic.sample(free, min(len(free), self._draw_count(turnover + max(0, change))))
            for seat in arrivals:
                seat.status = "occupied"

            movers = [seat for seat in occupied if seat.status == "occupied"]
            free = [seat for seat in free if seat.status == "available"]
            moves = 0
            for origin in self._traffic.sample(movers, min(len(movers), self._draw_count(len(movers) * .007))):
                destinations = [seat for seat in free if (seat.floor, seat.zone) != (origin.floor, origin.zone)]
                if destinations:
                    dest = self._traffic.choice(destinations)
                    dest.status, origin.status = "occupied", "available"
                    free.remove(dest)
                    free.append(origin)
                    moves += 1
            self._history.append(self._sample(len(arrivals), len(departures), moves))
            if self.minute in self._actions:
                self._replay_actions()
            return True
