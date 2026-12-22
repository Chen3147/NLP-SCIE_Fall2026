"""Recalculate the first call, strict full chain, and observed outcomes separately."""
from collections import Counter
from pathlib import Path
import argparse
import json

from check_autonomy import HERE, cases, score, summarize

def load(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines()]

def review(path):
    group = load(path)
    labels = cases()
    if [r["question"] for r in group]!=[c["question"] for c in labels]:
        raise ValueError("请使用完整、同顺序的 40 题结果")
    stats=Counter()
    for i,(r,case) in enumerate(zip(group,labels),1):
        calls = [dict(name=e["name"],args=e["arguments"]) for e in r["events"]
                 if e["type"]=="call" and e["step"]==1]
        s = score(case,calls)
        steps = [e for e in r["events"] if e["type"]=="step"]
        stats["open"] += bool(steps and steps[0].get("mode")=="open" and len(steps[0]["choices"])==5)
        stats["tool"] += s["tool_ok"]
        stats["joint"] += s["joint_ok"]
        stats["strict"] += r["passed"]
        stats["read_only"] += case["kind"]!="assign"
        stats["unwanted"] += case["kind"]!="assign" and r["wrote"]
        stats["steps"] += len(steps)
        # Keep original marks intact. This secondary metric allows error recovery,
        # still requiring the expected answer and state and a non-limited termination.
        end = r["events"][-1]
        result = (end["type"]=="done" and not end["limited"] and
                  all(v for k,v in r["checks"].items() if k not in ("calls","completed")))
        stats["outcome"] += result
        if not r["passed"] or not s["joint_ok"]:
            print(i,r["question"],calls,"strict",r["passed"],"outcome",result)
    print(dict(stats))

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--first",type=Path,default=HERE/"autonomy-first.jsonl")
    parser.add_argument("--live",type=Path,default=HERE/"autonomy-live.jsonl")
    parser.add_argument("--pairs",type=Path,default=HERE/"autonomy-replay.jsonl")
    args=parser.parse_args()
    rows=load(args.first)
    for arm in ("base","prompt","legacy"):
        assert [r["question"] for r in rows if r["arm"]==arm]==[c["question"] for c in cases()]
    summarize(rows)
    review(args.live)
    probes=load(args.pairs)
    assert len(probes)==6
    for a,b in zip(probes[::2],probes[1::2]):
        assert a["tools"]==b["tools"] and a["messages"][:-1]==b["messages"][:-1]
        assert a["messages"][-1]!=b["messages"][-1]
    print("paired probes (tool + key arguments)",sum(r["passed"] for r in probes),"/",len(probes))
