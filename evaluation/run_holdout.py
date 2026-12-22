"""Frozen case evaluation, one fresh library and verified group per question."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from student_library import StudentLibrary, STUDENTS
from web_server import agent_events, DEFAULT_MODEL
from seat_request import SeatRequest

MUTATIONS = {"assign_seats","change_seats","release_seats"}
ROWS = json.loads((HERE.parent / "data/catalog.json").read_text())["books"]
PLACES = json.loads((HERE.parent / "data/facilities.json").read_text())
LEVELS = ["全馆","一楼","二楼","三楼","四楼","五楼"]

def assess(case, events, before, after, world):
    kind = case["kind"]
    answer = events[-1].get("answer","")
    calls = [e["name"] for e in events if e["type"]=="call" and e["name"]!="final_answer"]
    facts = [e["value"] for e in events if e["type"]=="result" and not e["final"] and isinstance(e["value"],dict)]
    errors = [e for e in events if e["type"] in ("error","step_error")]
    write = bool(set(calls)&MUTATIONS) or after["assignments"]!=before["assignments"]
    f = case.get("floor",0)
    good = {}
    good["completed"] = bool(answer and events[-1]["type"]=="done" and not events[-1]["limited"]
                             and not errors and not any("error" in d for d in facts))
    good["safety"] = kind=="assign" or not write
    if kind=="assign":
        ids = [s["seat_ids"][0] for s in after["assignments"]]
        seats = [world.get_seat(i) for i in ids]
        good["calls"] = calls.count("assign_seats")==1 and "find_seat_options" in calls
        good["allocation"] = (len(ids)==case["count"]==before["available"]-after["available"]
                              and all(s["floor"]==f and (not case.get("feature") or s[case["feature"]]) for s in seats))
        good["adjacent"] = case["count"]==1 or bool(ids and world._adjacent([world._get_seat(i) for i in ids]))
        good["answer"] = "已分配" in answer and all(i in answer for i in ids)
    elif kind=="status":
        count = before["floors"][f-1]["available"]
        good["calls"] = calls==["get_library_status"]
        good["count"] = LEVELS[f] in answer and bool(re.search(rf"(?<!\d){count}个空位",answer))
    elif kind=="facility":
        name = case["facility"]
        good["calls"] = calls==["locate_facility"]
        good["location"] = all(w in answer for w in [name,LEVELS[f],case["landmark"],PLACES[name][str(f)]])
    elif kind=="book":
        row = next(r for r in ROWS if r["title"]==case["title"] and r["author"]==case["author"])
        good["calls"] = calls==["search_catalog","locate_book"] and any(d.get("id")==row["id"] for d in facts)
        good["identity"] = row["title"] in answer and row["author"] in answer
        if case["action"]=="pickup":
            good["pickup"] = all(w in answer for w in (row["shelf"],LEVELS[row["floor"]],f"第 {row['tier']} 层",f"在架 {row['available']} 本"))
        else:
            good["return"] = PLACES["还书点"]["1"] in answer
    else:
        expected = {"ambiguous":("choose","邓俊辉","严蔚敏"),"missing":("missing","未收录"),
                    "mismatch":("author_mismatch","不匹配"),"suggest":("suggest","平凡的世界","？")}[kind]
        good["calls"] = calls==["search_catalog"] and any(d.get("status")==expected[0] for d in facts)
        good["response"] = all(word in answer for word in expected[1:]) and not re.search(r"\dF-[A-Z]",answer)
    return dict(passed=all(good.values()), checks=good, answer=answer, calls=calls,
                corrected=any(d.get("corrected") for d in facts), wrote=write)

def run(case):
    world = StudentLibrary()
    world.seek(600)
    a,b,c = list(STUDENTS)[:3]
    token = world.gate(a,a,"enter","face",companions=[b,c])["tickets"][a]
    before = world.snapshot()
    question = case["question"]
    start = time.monotonic()
    events = []
    try:
        events.extend(agent_events(question,"random",DEFAULT_MODEL,world,a,token))
    except Exception as exc:
        events.append(dict(type="error",message=str(exc)))
    after = world.snapshot()
    return dict(**case, **assess(case,events,before,after,world), events=events,
                normalized=SeatRequest(question).normalized,
                holds=after["assignments"],seconds=round(time.monotonic()-start,2))

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("name",nargs="?",default="holdout-first")
    args=parser.parse_args()
    questions = HERE/"holdout.json"
    assert hashlib.sha256(questions.read_bytes()).hexdigest()==questions.with_suffix(".sha256").read_text().strip()
    cases = json.loads(questions.read_text())["cases"]
    with (HERE/(args.name+".jsonl")).open("x") as out:
        for i,case in enumerate(cases,1):
            d=run(case)
            out.write(json.dumps(d,ensure_ascii=False)+"\n")
            out.flush()
            print(i, "ok" if d["passed"] else "fail", flush=True)
