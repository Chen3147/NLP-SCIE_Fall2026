"""Local gate simulation. Faces/cards are synthetic roster choices, never biometric data."""
from copy import deepcopy
from secrets import token_urlsafe
from uuid import uuid4

from daily_simulator import DailySeatSimulator, END
from seat_simulator import Assignment, SimulatorError
from seat_options import Selection, describe

STUDENTS = {str(20260001+i): name for i, name in enumerate(
    ("林晓", "陈阳", "周宁", "叶欣", "唐可", "江帆", "方雨", "沈川"))}


def reject(code, message):
    raise SimulatorError(code, message, 409)


class StudentLibrary(DailySeatSimulator):
    def _reset(self):
        self.log = []
        self.pending = {}
        super()._reset()

    def seek(self, minute):
        with self._lock:
            history = self.log
            if minute != self.minute:
                self.pending.clear()
            result = super().seek(minute)
            self.log = history
            return result

    def _visit(self, student):
        if self.minute < END:
            for event in reversed(self.log):
                if event["minute"] <= self.minute and event["student"] == student:
                    if event["action"] == "入馆":
                        return event
                    if event["action"] == "离馆":
                        break
        return None

    def _editable(self, student):
        if self.minute >= END:
            reject("closed", "已闭馆，全部座位已释放。")
        if any(e["student"] == student and e["minute"] > self.minute for e in self.log):
            reject("past", "正在回看该学生的历史记录，请跳到最近一次操作之后再修改。")

    def _log(self, student, action, details="", **extra):
        self.log.append(dict(minute=self.minute, student=student, action=action, details=details, **extra))
        self.pending.pop(student, None)

    def _owned(self, student):
        return next((a for a in self._assignments.values() if a.student == student), None)

    def _verify(self, student, token):
        if not isinstance(student, str) or student not in STUDENTS:
            reject("outside", "请先模拟刷脸入馆。")
        visit = self._visit(student)
        if not visit or not token or visit["token"] != token:
            reject("outside", "请先模拟刷脸入馆，再分配或管理座位。")
        return visit

    def roster(self):
        with self._lock:
            return [{"id": sid, "name": name, "inside": bool(self._visit(sid))}
                    for sid, name in STUDENTS.items()]

    def personal(self, student, token):
        with self._lock:
            visit = self._verify(student, token)
            a = self._owned(student)
            seat = self._seats[a.seat_ids[0]] if a else None
            return dict(student=student, name=STUDENTS[student], entered=visit["minute"],
                        seat=describe(seat) if seat else None, since=a.since if a else None,
                        assignment_id=a.assignment_id if a else None,
                        floor=seat.floor if seat else None,
                        zone=self._zones[seat.floor, seat.zone]["name"] if seat else None,
                        history=[{k: e[k] for k in ("minute", "action", "details")}
                                 for e in self.log if e["student"] == student and e["minute"] <= self.minute][-8:])

    def gate(self, student, scanned, direction, method, token="", companions=None):
        with self._lock:
            if not isinstance(student, str) or student not in STUDENTS or scanned != student:
                reject("mismatch", "模拟凭证与当前学生不匹配，未改变入馆或座位状态。")
            self._editable(student)
            if direction == "enter" and method == "face":
                if companions is None:
                    companions = []
                if not isinstance(companions, list) or any(not isinstance(s, str) or s not in STUDENTS for s in companions):
                    reject("unknown", "同行学生不在模拟名单中。")
                group = [student, *companions]
                if len(set(group)) != len(group):
                    reject("duplicate", "不能重复登记同一学生。")
                for sid in group:
                    self._editable(sid)
                    if self._visit(sid):
                        reject("inside", STUDENTS[sid] + "已在馆内，不能重复入馆。")
                tickets = {sid: token_urlsafe(24) for sid in group}
                for sid in group:
                    self._log(sid, "入馆", "模拟刷脸", token=tickets[sid], group=tickets)
                return dict(tickets=tickets, message=f"{len(group)} 人已模拟刷脸入馆。")
            if direction != "exit" or method not in ("card", "face"):
                reject("method", "入馆须刷脸，出馆可刷脸或刷学生证。")
            self._verify(student, token)
            a = self._owned(student)
            seat = a.seat_ids[0] if a else ""
            if a:
                self._free(a)
            label = "刷脸" if method == "face" else "刷学生证"
            self._log(student, "离馆", label + (" · 释放 " + seat if seat else ""))
            return dict(message=f"{STUDENTS[student]} 已{label}离馆。" + (f"已释放 {seat}。" if seat else ""), released=seat)

    def _free(self, item):
        del self._assignments[item.assignment_id]
        item.status = "released"
        self._seats[item.seat_ids[0]].status = "available"
        self._record(item)

    def release_mine(self, student, token, expected, generation):
        with self._lock:
            self._verify(student, token)
            self._editable(student)
            item = self._owned(student)
            if generation != self.generation or not item or item.assignment_id != expected:
                reject("stale", "座位已变化，请重新查询。")
            seat = item.seat_ids[0]
            self._free(item)
            self._log(student, "退座", seat)
            return dict(released=seat, message=f"已释放 {seat}，你仍在馆内。")

    def commit_students(self, student, token, ids, generation, *, replace=None, selection=None):
        # Validate the whole group before changing any seat, under the traffic lock.
        with self._lock:
            visit = self._verify(student, token)
            self._editable(student)
            if generation != self.generation:
                reject("reset", "模拟时间已切换，请重新查询。")
            previous = self._owned(student)
            if replace is not None:
                if not previous or previous.assignment_id != replace or len(ids) != 1:
                    reject("stale", "原座位已变化，无法换座。")
            elif previous:
                reject("duplicate", f"你已有座位 {previous.seat_ids[0]}，可以说“换个靠窗的”。")
            people = [student]
            if len(ids) > 1:
                people += [s for s, ticket in visit["group"].items() if s != student
                           and (self._visit(s) or {}).get("token") == ticket and not self._owned(s)][:len(ids)-1]
            if len(people) != len(ids):
                reject("party", f"本组有 {len(people)} 人可选座，人数不足。请与同行学生一起刷脸入馆。")
            for sid in people:
                self._editable(sid)
            seats = [self._get_seat(i) for i in ids]
            if len(set(ids)) != len(ids) or len({(s.floor,s.zone) for s in seats}) != 1:
                reject("invalid_group", "请选同一区域内的不同座位。")
            if any(s.status != "available" for s in seats):
                reject("seat_unavailable", "座位刚被占用，请重新选座。")
            if any(set(ids).intersection(a.seat_ids) for m, events in self._actions.items()
                   if m > self.minute for a in events if a.status in ("assigned", "occupied")):
                reject("future_conflict", "之后已有分配记录，请换座。")
            if previous:
                self._free(previous)
            result = []
            for sid, seat in zip(people, seats):
                item = Assignment(uuid4().hex[:12], [seat.seat_id], True, "occupied", sid, self.minute)
                self._assignments[item.assignment_id] = item
                seat.status = "occupied"
                self._record(item)
                self._log(sid, "换座" if previous else "入座",
                          (previous.seat_ids[0] + " → " if previous else "") + seat.seat_id,
                          assignment_id=item.assignment_id, selection=deepcopy(selection))
                result.append(item)
            return dict(minute=self.minute, assignment=dict(
                assignment_id=result[0].assignment_id, seat_ids=ids, status="occupied",
                adjacent=self._adjacent(seats), owners=[STUDENTS[s] for s in people]),
                old=previous.seat_ids[0] if previous else None)

    def update_assignment(self, assignment_id, action):
        with self._lock:
            if isinstance(assignment_id, str) and (item := self._assignments.get(assignment_id)) and item.student:
                reject("protected", "实名座位须由本人退座，或验证离馆后释放。")
            return super().update_assignment(assignment_id, action)

    def repeat_selection(self, assignment_id):
        with self._lock:
            for event in reversed(self.log):
                if event.get("assignment_id") == assignment_id and event.get("selection"):
                    spec = deepcopy(event["selection"])
                    spec.count, spec.adjacent, spec.seat_id = 1, False, ""
                    spec.at_least_one.clear()
                    return spec
            return Selection()

    def alternative(self, request, floor):
        """Preview an exact match on another floor. Never silently relax constraints."""
        with self._lock:
            if not floor or request.other or len(request.floors) != 1 or request.read_only:
                return None
            if request.generation != self.generation or request.selection.seat_id or request.selection.zone:
                return None
            matches = request.selection.candidates(self, 0)
            if not matches:
                return None
            target = matches[0]["floor"]
            if request.student in STUDENTS and self._visit(request.student):
                self._verify(request.student, request.token)
                self.pending[request.student] = (request.token, self.generation, self.minute, request.conversation,
                                                  deepcopy(request.selection), target, request.management)
            return target

    def continuation(self, student, token, conversation=None):
        with self._lock:
            if not isinstance(student, str):
                return None
            item = self.pending.get(student)
            if (item and item[:2] == (token, self.generation) and self.minute - item[2] <= 15
                    and item[3] == conversation and self._visit(student)):
                self.pending.pop(student, None)
                return deepcopy(item[4:])
            return None

    def map_assign(self, body):
        with self._lock:
            student, token = body.get("student"), body.get("token")
            self._verify(student, token)
            spec = Selection(count=body.get("count", 1), zone=body.get("zone") or "",
                             seat_id=body.get("seat_id") or "")
            generation, _, options = self.options(spec, body.get("floor", 0))
            if not options:
                reject("insufficient_seats", "指定范围内没有符合条件的座位。")
            return self.commit_students(student, token, [s["id"] for s in options[0]["seats"]], generation)
