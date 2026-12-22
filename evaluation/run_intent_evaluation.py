"""Run the intent-reader prompts against the local model and record each check.

The cases separate three questions the assistant asks the model:
1. what the student's whole sentence is doing (intent),
2. whether it accepts or declines the pending offer,
3. how an omitted library query should be completed.
"""

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import intent
from run_agent import DEFAULT_MODEL

CASES = Path(__file__).with_name("intent_cases.json")
PENDING = "要我帮你查查图书馆靠窗的空位吗？"
LAST_ANSWER = "这样的天气，坐在窗边看书会很舒服。要我帮你查查图书馆靠窗的空位吗？"


def check_intent(case, model):
    context = dict(case["context"])
    context["当前学生的话"] = case["question"]
    result = intent.classify(case["question"], context, model)
    passed = bool(result and result["domain"] == case["domain"]
                  and result["followup"] == case["followup"])
    return {"kind": "intent", "input": case["question"], "expected": {
        "domain": case["domain"], "followup": case["followup"]}, "got": result, "passed": passed}


def check_offer(case, model):
    result = intent.offer_response(case["question"], PENDING, LAST_ANSWER, model)
    return {"kind": "offer", "input": case["question"], "expected": case["offer_reply"],
            "got": result, "passed": result == case["offer_reply"]}


def check_followup(case, model):
    context = dict(case["context"])
    context["当前学生的话"] = case["question"]
    query = intent.resolve_followup(case["question"], context, model) or ""
    if case.get("empty"):
        passed = query.strip() == ""
    else:
        passed = all(any(token in query for token in group) for group in case["any"])
    return {"kind": "followup", "input": case["question"], "expected": case.get("any", "空字符串"),
            "got": query, "passed": passed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    rows = []
    with args.output.open("x", encoding="utf-8") as output:
        for name, runner in (("intent", check_intent), ("offers", check_offer), ("followups", check_followup)):
            for case in cases[name]:
                started = time.monotonic()
                try:
                    row = runner(case, args.model)
                except Exception as error:  # Keep the failure in the record.
                    row = {"kind": name, "input": case["question"], "got": None,
                           "expected": case.get("domain", case.get("offer_reply", case.get("any"))),
                           "passed": False, "error": f"{type(error).__name__}: {error}"}
                row["seconds"] = round(time.monotonic() - started, 2)
                rows.append(row)
                output.write(json.dumps(row, ensure_ascii=False) + "\n")
                output.flush()
                print(("ok  " if row["passed"] else "FAIL"), name, row["input"], "->", row["got"], flush=True)
    for kind in ("intent", "offer", "followup"):
        subset = [row for row in rows if row["kind"] == kind]
        passed = sum(1 for row in subset if row["passed"])
        print(f"{kind}: {passed}/{len(subset)}", flush=True)


if __name__ == "__main__":
    main()
