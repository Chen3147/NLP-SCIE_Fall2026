"""Check the synthetic catalog, directory and read-only policy without an LLM."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from campus_tools import build_tools
from library_info import BOOKS, FACILITIES, ZONES, book_fields, info_answer, lookup
from seat_request import SeatRequest
from student_library import StudentLibrary, STUDENTS


def check():
    world = StudentLibrary()
    student = next(iter(STUDENTS))
    token = world.gate(student,student,"enter","face")["tickets"][student]
    world.commit_students(student,token,["1F-A01"],world.generation)
    before = world.snapshot()["assignments"]
    assert len({b["id"] for b in BOOKS}) == len(BOOKS)
    for b in BOOKS:
        assert (b["floor"],b["zone"]) in ZONES
        assert b["shelf"].startswith(f'{b["floor"]}F-{b["zone"]}-')
        for q in (f'《{b["title"]}》{b["author"]} 在哪', f'{b["author"]}《{b["title"]}》去哪还'):
            req = SeatRequest(q, student,token)
            assert req.read_only and not req.seat_intent and req.book_query, q
            tools = {t.name:t for t in build_tools(1,None,world=world,request=req)}
            found = json.loads(tools["search_catalog"](title=b["title"],author=b["author"]))
            assert found["status"]=="exact" and found["records"][0]["id"]==b["id"], (q,found)
            req.record_id = b["id"]
            assert json.loads(tools["locate_book"](record_id="Z"))["error"]=="invalid_record"
            location = json.loads(tools["locate_book"](record_id=b["id"]))
            answer = info_answer(req,[found,location])
            if req.return_book:
                assert "还书机" in answer and b["shelf"] not in answer
            elif b["available"]:
                assert b["shelf"] in answer and "取书" in answer
            else:
                assert "全部借出" in answer and b["shelf"] not in answer
    for q,mode in (("《三体》鲁迅","author_mismatch"), ("《三体》刘慈新","suggest"),
                   ("《活着》钱钟书","author_mismatch"),("《没有这一本》","missing"),
                   ("数据结构","choose"),("余华的书有哪些","choose"),("钱钟书 围城","exact")):
        assert lookup(*book_fields(q))["status"]==mode, q
    for name,locations in FACILITIES.items():
        for f,point in locations.items():
            req=SeatRequest(f"{f}楼{name}在哪",student,token)
            assert req.place==name and req.read_only and not req.seat_intent
            tools={t.name:t for t in build_tools(1,None,world=world,request=req)}
            result=json.loads(tools["locate_facility"](facility=name,floor=int(f)))
            assert point in info_answer(req,[result])
            req.book=True
            assert "error" in json.loads(tools["assign_seats"](option=1))
    assert world.snapshot()["assignments"]==before
    print("Passed",len(BOOKS),"titles x 2 actions, 7 matching checks,",
          sum(len(p) for p in FACILITIES.values()),"locations. No seat changes.")


if __name__=="__main__":
    check()
