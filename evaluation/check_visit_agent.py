"""Exercise the six-tool Agent with Ollama on an isolated student visit."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from student_library import StudentLibrary, STUDENTS
from web_server import DEFAULT_MODEL, agent_events


def check():
    world = StudentLibrary()
    world.seek(600)
    a, b, c = list(STUDENTS)[:3]
    tickets = world.gate(a, a, "enter", "face", companions=[b,c])["tickets"]

    def ask(text, *required):
        events = list(agent_events(text, "random", DEFAULT_MODEL, world, a, tickets[a]))
        names = [e["name"] for e in events if e["type"] == "call"]
        print(text, names, events[-1]["answer"], flush=True)
        assert events[-1]["type"] == "done" and not events[-1]["limited"]
        assert all(tool in names for tool in required)
        return events[-1]

    def seat(s):
        return world.personal(s, tickets[s])["seat"]

    ask("三楼还有几个空位？", "get_library_status")
    ask("五楼3连坐", "find_seat_options", "assign_seats")
    original = [seat(s)["id"] for s in (a, b, c)]
    assert all(i.startswith("5F") for i in original)
    assert world._adjacent([world._get_seat(i) for i in original])
    assert original[0] in ask("我的座位在哪", "get_my_seats")["answer"]
    ask("换到三楼靠窗", "get_my_seats", "find_seat_options", "change_seats")
    first = seat(a)
    assert first["id"].startswith("3F") and "靠窗" in first["features"]
    ask("换一个", "change_seats")
    assert first != seat(a) and "靠窗" in seat(a)["features"]
    assert ask("我走了")["exit"] and seat(a)
    ask("退座", "get_my_seats", "release_seats")
    assert not seat(a) and [seat(b)["id"], seat(c)["id"]] == original[1:]
    world.gate(b, b, "exit", "card", tickets[b])
    world.gate(c, c, "exit", "face", tickets[c])
    assert not world.snapshot()["assignments"]


if __name__ == "__main__":
    check()
