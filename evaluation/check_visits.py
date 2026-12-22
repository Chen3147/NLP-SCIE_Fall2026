"""Run from project root with .venv/bin/python evaluation/check_visits.py [-v]."""
import json
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from campus_tools import build_tools
from seat_request import SeatRequest
from seat_simulator import SimulatorError
from student_library import StudentLibrary, STUDENTS

A, B, C = list(STUDENTS)[:3]


class Visits(unittest.TestCase):
    def setUp(self):
        self.w = StudentLibrary()
        self.keys = self.w.gate(A, A, "enter", "face", companions=[B, C])["tickets"]

    def assign(self, seats, who=A, replace=None):
        return self.w.commit_students(who, self.keys[who], seats, self.w.generation, replace=replace)

    def state(self, who=A):
        return self.w.personal(who, self.keys[who])

    def exit(self, who=A, method="face"):
        return self.w.gate(who, who, "exit", method, self.keys[who])

    def test_credentials(self):
        for incoming in (None, "", "invalid", self.keys[B]):
            with self.assertRaises(SimulatorError):
                self.w.commit_students(A, incoming, ["1F-A01"], self.w.generation)
        with self.assertRaises(SimulatorError):
            self.w.gate(A, A, "enter", "face")
        self.exit()
        with self.assertRaises(SimulatorError):
            self.w.gate(A, A, "enter", "card")
        with self.assertRaises(SimulatorError):
            self.w.gate(A, B, "enter", "face")
        self.w.gate(A, A, "enter", "face")
        with self.assertRaises(SimulatorError):
            self.assign(["1F-A01"])

    def test_independent_exit(self):
        self.assign(["3F-A01","3F-A02","3F-A03"])
        with self.assertRaises(SimulatorError):
            self.w.gate(A, B, "exit", "card", self.keys[A])
        self.assertEqual(self.w.snapshot()["occupied"], 3)
        self.assertEqual(self.exit(A, "card")["released"], "3F-A01")
        self.assertEqual(self.w.get_seat("3F-A01")["status"], "available")
        self.assertEqual(self.exit(B)["released"], "3F-A02")
        self.assertEqual(self.state(C)["seat"]["id"], "3F-A03")
        with self.assertRaises(SimulatorError):
            self.exit(B)
        self.assertEqual(self.w.snapshot()["occupied"], 1)

    def test_concurrent_claim(self):
        def claim(seat):
            try:
                self.assign([seat])
                return 1
            except SimulatorError:
                return 0
        with ThreadPoolExecutor(3) as pool:
            self.assertEqual(sum(pool.map(claim, ["1F-A01","1F-A02","1F-A03"])), 1)

    def test_exchange_and_release(self):
        self.assign(["1F-A01", "1F-A02"])
        old = self.state()["assignment_id"]
        with self.assertRaises(SimulatorError):
            self.w.update_assignment(old, "release")
        with self.assertRaises(SimulatorError):
            self.assign(["1F-A02"], replace=old)
        self.assertEqual(self.state()["seat"]["id"], "1F-A01")
        self.assign(["2F-A03"], replace=old)
        self.assertEqual(self.w.get_seat("1F-A01")["status"], "available")
        with self.assertRaises(SimulatorError):
            self.w.release_mine(A, self.keys[A], old, self.w.generation)
        self.w.release_mine(A, self.keys[A], self.state()["assignment_id"], self.w.generation)
        self.assertIsNone(self.state()["seat"])
        self.assertEqual(self.state(B)["seat"]["id"], "1F-A02")

    def test_guest_map_and_stale_requests(self):
        with self.assertRaises(SimulatorError):
            self.w.map_assign({"seat_id":"3F-A03"})
        with self.assertRaises(SimulatorError):
            self.assign(["1F-A01", "1F-A02", "1F-A03", "1F-A04"])
        self.assertFalse(self.w.snapshot()["assignments"])
        gen = self.w.generation
        self.w.seek(485)
        with self.assertRaises(SimulatorError):
            self.w.commit_students(A, self.keys[A], ["1F-A01"], gen)

    def test_real_time_replay(self):
        self.assign(["1F-A01","1F-A02"])
        self.w.seek(600)
        self.exit(A)
        self.w.seek(720)
        after = self.w.snapshot()
        self.w.seek(480)
        self.assertEqual(self.state()["seat"]["id"], "1F-A01")
        with self.assertRaises(SimulatorError):
            self.exit(A)
        self.w.seek(720)
        again = self.w.snapshot()
        for k in ("occupied","available","history","assignments","floors"):
            self.assertEqual(after[k], again[k])
        self.assertEqual(self.state(B)["seat"]["id"], "1F-A02")
        self.w.seek(1320)
        self.assertFalse(any(person["inside"] for person in self.w.roster()))
        self.assertFalse(self.w.snapshot()["assignments"])
        self.w.reset()
        self.assertFalse(self.w.log)

    def test_protected_tool(self):
        for q in ("哪里有厕所", "只查三楼", "我走了", "不要退座", "怎么退座", "退座吗？"):
            req = SeatRequest(q, A, self.keys[A])
            self.assertNotEqual(req.management, "release")
            tools = build_tools(1, None, world=self.w, request=req)
            self.assertEqual(len(tools), 9)
            self.assertIn("error", json.loads(next(t for t in tools if t.name == 'release_seats')()))
        self.assertTrue(self.state())


if __name__ == "__main__":
    unittest.main()
