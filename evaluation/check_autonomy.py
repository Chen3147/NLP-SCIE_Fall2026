"""Compare model proposals before any execution, validation or repair."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from decision_prompt import DETAILED_PROMPT
from run_agent import create_model, create_agent, DEFAULT_MODEL, SIMULATION_DATE
from student_library import StudentLibrary
from library_info import facility_name

BASE = "你是图书馆助手。根据读者需求，每轮只调用一个工具，不得编造查询结果。"
# Manually annotated from the supplied texts, not from the runtime parser.
EXTRA = {"missing": ("秋天的课桌", ""), "ambiguous": ("数据结构", ""),
         "mismatch": ("三体", "余华"), "suggest": ("平凡的世介", "路遥")}
NAMES = {"assign":"find_seat_options","status":"get_library_status","facility":"locate_facility"}

def score(case, proposals):
    kind = case["kind"]
    name = NAMES.get(kind, "search_catalog")
    ok = len(proposals) == 1 and proposals[0]["name"] == name
    args = proposals[0]["args"] if ok else None
    valid = ok and isinstance(args, dict)
    if valid and kind in NAMES:
        valid = type(args.get("floor")) is int and args["floor"] == case["floor"]
        if kind == "facility":
            valid &= (not args.keys() - {"floor","facility"} and
                      facility_name(str(args.get("facility",""))) == case["facility"])
        elif kind == "status":
            valid &= not args.keys() - {"floor","select_seat"} and args.get("select_seat",False) is False
        else:
            valid &= (not args.keys() - {"floor","count","required","preview_only"} and
                      type(args.get("count",1)) is int and args.get("count",1) == case["count"]
                      and args.get("preview_only",False) is False
                      and args.get("required","") == case.get("feature",""))
    elif valid:
        title, author = EXTRA.get(kind, (case.get("title"),case.get("author")))
        valid = (not args.keys() - {"title","author"} and args.get("title") == title
                 and args.get("author","") == author)
    return dict(expected=name,tool_ok=ok,joint_ok=bool(valid))

def cases():
    path = HERE/"holdout.json"
    assert hashlib.sha256(path.read_bytes()).hexdigest()==path.with_suffix(".sha256").read_text().strip()
    return json.loads(path.read_text())["cases"]

def summarize(rows):
    for arm in sorted({r["arm"] for r in rows}):
        group=[r for r in rows if r["arm"]==arm]
        print(arm,len(group),Counter(len(r["tools"]) for r in group),
              sum(r["tool_ok"] for r in group),sum(r["joint_ok"] for r in group),
              "mean seconds",round(sum(r["seconds"] for r in group)/len(group),2))
        for r in group:
            if not r["joint_ok"]:
                print(r["i"],r["question"],r["expected"],r["proposals"])

def test(model, world, case, arm):
    agent=create_agent(model,20261101,SIMULATION_DATE,"random",world)
    agent.open_first=False
    stream=agent.run(case["question"],stream=True)
    agent.step_number=1
    try:
        if arm=="legacy":
            messages=agent.write_memory_to_messages()
            tools=agent.tools_and_managed_agents
        else:
            messages=[dict(role="system",content=BASE if arm=="base" else DETAILED_PROMPT),
                      dict(role="user",content=agent.request.normalized)]
            tools=list(agent.tools.values())
        start=time.monotonic()
        chat=model.generate(messages,stop_sequences=["Observation:","Calling tools:"],tools_to_call_from=tools)
        calls=[]
        for c in chat.tool_calls or []:
            args=c.function.arguments
            if isinstance(args,str):
                try: args=json.loads(args)
                except ValueError: pass
            calls.append(dict(name=c.function.name,args=args))
        return dict(arm=arm,question=case["question"],normalized=agent.request.normalized,
                    model=model.model_id,tools=[t.name for t in tools],prompt=messages[0]["content"],
                    proposals=calls,seconds=round(time.monotonic()-start,3),**score(case,calls))
    finally:
        stream.close()

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--summary",action="store_true")
    options=parser.parse_args()
    if options.summary:
        summarize([json.loads(line) for line in options.output.read_text().splitlines()])
    else:
        m=create_model(DEFAULT_MODEL)
        w=StudentLibrary()
        w.seek(600)
        with m.client,options.output.open("x") as log:
            for arm in ("base","prompt","legacy"):
                for i,case in enumerate(cases(),1):
                    row=dict(i=i,**test(m,w,case,arm))
                    print(json.dumps(row,ensure_ascii=False),file=log,flush=True)
                    print(arm,i,row["proposals"],row["joint_ok"],flush=True)
