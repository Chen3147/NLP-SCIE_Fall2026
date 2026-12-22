"""Selection against the current simulated map. Each offer is local to one run."""

from dataclasses import dataclass, field

from seat_simulator import SimulatorError

FEATURES = {
    "restroom": "近卫生间", "far_restroom": "远离卫生间",
    "window": "靠窗", "aisle": "靠过道", "cubicle": "隔间", "power": "有电源",
    "no_power": "无电源", "open": "开放座", "no_window": "不靠窗", "no_aisle": "远离过道",
}


OPPOSITES = {
    feature: other
    for a, b in (("window", "no_window"), ("aisle", "no_aisle"), ("power", "no_power"),
                 ("cubicle", "open"), ("restroom", "far_restroom"))
    for feature, other in ((a, b), (b, a))
}


def features(seat):
    result = {"power" if seat.power else "no_power", "cubicle" if seat.cubicle else "open"}
    result.add("window" if seat.window else "no_window")
    result.add("aisle" if seat.aisle else "no_aisle")
    result.add("restroom" if seat.restroom else "far_restroom")
    return result


def describe(seat):
    labels = [FEATURES[key] for key in FEATURES if key in features(seat) and key not in ("no_window", "no_aisle", "far_restroom")]
    return {"id": seat.seat_id, "features": labels}


@dataclass
class Selection:
    count: int = 1
    adjacent: bool = False
    required: set = field(default_factory=set)
    either: set = field(default_factory=set)
    preferred: set = field(default_factory=set)
    at_least_one: set = field(default_factory=set)
    zone: str = ""
    seat_id: str = ""

    def candidates(self, world, floor):
        if type(self.count) is not int or self.count < 1:
            raise SimulatorError("invalid_count", "人数必须是正整数。")
        if type(floor) is not int or floor not in range(6):
            raise SimulatorError("invalid_floor", "楼层范围为一至五楼。")
        ranked = []
        for (level, code), zone in world._zones.items():
            if floor and level != floor or self.zone and self.zone not in (code, zone["name"]):
                continue
            available = [s for s in world._seats.values()
                         if (s.floor, s.zone) == (level, code) and s.status == "available"
                         and (not self.seat_id or s.seat_id == self.seat_id)
                         and (not self.either or self.either & features(s))
                         and self.required <= features(s)]
            if len(available) < self.count:
                continue
            groups = []
            for start in range(len(available) - self.count + 1):
                group = available[start:start + self.count]
                if world._adjacent(group):
                    groups.append(group)
            if not self.adjacent and self.count > 1:
                # A non-contiguous option may satisfy preferences better.
                pool = available.copy()
                chosen = []
                remaining = self.at_least_one.copy()
                for _ in range(self.count):
                    best = max(pool, key=lambda s: (len(features(s) & remaining), len(features(s) & self.preferred)))
                    chosen.append(best)
                    remaining -= features(best)
                    pool.remove(best)
                chosen.sort(key=lambda s: (s.row, s.column))
                if not world._adjacent(chosen):
                    groups.append(chosen)
            for group in groups:
                covered = set().union(*(features(s) for s in group))
                if not self.at_least_one <= covered:
                    continue
                adjacent = world._adjacent(group)
                score = (len(covered & self.preferred), adjacent,
                         sum(len(features(s) & self.preferred) for s in group))
                option = {"floor": level, "zone": code, "name": zone["name"], "adjacent": adjacent,
                          "seats": [describe(s) for s in group]}
                ranked.append((score, option))
        ranked.sort(key=lambda pair: pair[0], reverse=True)
        return [option for _, option in ranked[:3]]
