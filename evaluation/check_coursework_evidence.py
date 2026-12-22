"""Reproduce local-model tool evidence and a restart-based study-memory comparison."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

import web_server as app
from evaluation.run_evaluation import simulate_timeout
from learning.courses import BANKS
from learning.memory import Learning

STUDENT = next(iter(app.STUDENTS))
QUESTION = "图书馆三楼还有几个空位？"
PLAN = "安排数据结构自习"


def world():
    simulator = app.StudentLibrary(app.DEMO_SEED)
    simulator.seek(600)
    return simulator


def live(model, fault):
    simulator = world()
    captured = []
    original_model, original_agent = app.create_model, app.create_agent

    def model_factory(name):
        client = original_model(name)
        generate = client.generate

        def record(*args, **kwargs):
            response = generate(*args, **kwargs)
            for call in response.tool_calls or ():
                captured.append({"name": call.function.name, "arguments": call.function.arguments})
            return response
        client.generate = record
        return client

    def agent_factory(*args, **kwargs):
        agent = original_agent(*args, **kwargs)
        if fault:
            agent.tools["get_library_status"].forward = simulate_timeout
        return agent

    with patch.object(app, "create_model", model_factory), patch.object(app, "create_agent", agent_factory):
        events = list(app.agent_events(QUESTION, "random", model, simulator, online=True))
    answer = events[-1].get("answer", "")
    calls = [e for e in events if e["type"] == "call" and e["name"] != "final_answer"]
    first = captured[0] if captured else {}
    parameters = first.get("arguments")
    if isinstance(parameters, str):
        try:
            parameters = json.loads(parameters)
        except ValueError:
            parameters = None
    goal = first.get("name") == "get_library_status" and isinstance(parameters, dict) and parameters.get("floor") == 3
    expected = None
    if not fault:
        for e in events:
            value = e.get("value")
            if e["type"] == "result" and isinstance(value, dict):
                for row in value.get("floors", []):
                    if row["floor"] == 3:
                        expected = row["available"]
    passed = (
        goal and len(calls) == 1 and calls[0]["arguments"].get("floor") == 3
        and not simulator.snapshot()["assignments"] and not events[-1].get("limited")
        and (("超时" in answer and "空位" not in answer.replace("空位信息","")) if fault else
             expected is not None and f"{expected}个空位" in answer.replace(" ", ""))
    )
    return {"simulated_timeout": fault, "question": QUESTION, "raw_model_calls": captured,
            "events": events, "answer": answer, "expected_available": expected, "pass": passed}


class FixedClock(datetime):
    @classmethod
    def now(cls, tz=None):
        fixed = cls(2026, 12, 21, 1, 0, tzinfo=timezone.utc)
        return fixed.astimezone(tz) if tz else fixed.astimezone().replace(tzinfo=None)


def memory():
    with tempfile.TemporaryDirectory() as folder, patch("learning.memory.datetime", FixedClock):
        root = Path(folder)
        clean, seeded = root / "fresh", root / "history"

        def ask(directory, text, card=None, service=None):
            simulator = world()
            events = list(app.agent_events(text, "random", app.DEFAULT_MODEL, simulator,
                          STUDENT, learning=service or Learning(directory), card=card, online=False))
            assert events[-1]["type"] == "done", events[-1]
            assert not simulator.snapshot()["assignments"]
            return events[-1]

        baseline = ask(clean, PLAN)["plan"]["topic"]
        weak, _, options, correct = next(row for row in BANKS["ds"] if row[0] != baseline)
        service = Learning(seeded)
        quiz = ask(seeded, "练习", {"action":"quiz", "course":"ds", "topic":weak}, service)["quiz"]
        ask(seeded, "提交", {"action":"answer", "id":quiz["id"], "value":(correct+1)%len(options)}, service)
        persisted = ask(seeded, PLAN)["plan"]["topic"]  # new service, same SQLite
        fresh = ask(clean, PLAN)["plan"]["topic"]       # new service, separate SQLite
        fixed = ask(seeded, "修正", {"action":"correct", "id":quiz["id"], "value":True})["grade"]
        corrected = ask(seeded, PLAN)["plan"]["topic"]
        return {"prompt": PLAN, "fixed_utc": FixedClock.now(timezone.utc).isoformat(),
                "fresh_after_restart": fresh, "weak_topic_seeded": weak, "with_history_after_restart": persisted,
                "after_correcting_and_restarting": corrected,
                "pass": baseline == fresh == corrected and persisted == weak and fixed["correct"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=app.DEFAULT_MODEL)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--memory-only", action="store_true")
    args = parser.parse_args()
    result = {"memory": memory()}
    if not args.memory_only:
        result.update(model=args.model, live=[live(args.model, fault) for fault in (False, True)])
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
    print(json.dumps({"memory": result["memory"], "live": [
        {"fault": case["simulated_timeout"], "answer": case["answer"], "pass": case["pass"]}
        for case in result.get("live", [])]}, ensure_ascii=False))
    return 0 if result["memory"]["pass"] and all(case["pass"] for case in result.get("live", [])) else 1


if __name__ == "__main__":
    raise SystemExit(main())
