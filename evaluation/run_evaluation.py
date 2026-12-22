"""Run the fixed 30-case benchmark against the project's real local Agent."""

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from smolagents.agents import ToolOutput
from smolagents.memory import ActionStep, FinalAnswerStep, ToolCall
from smolagents.utils import AgentGenerationError, AgentMaxStepsError

from daily_simulator import DailySeatSimulator, SIMULATION_DATE
from run_agent import DEFAULT_MODEL, create_agent, create_model
from web_server import DEMO_SEED, observation_value
from student_library import StudentLibrary, STUDENTS

CASES_FILE = Path(__file__).with_name("questions.json")
BENCHMARK_DATE = SIMULATION_DATE


def simulate_timeout(*args, **kwargs):
    raise TimeoutError("模拟查询接口超时")


def signature(calls, unordered=False):
    normalized = []
    for name, arguments in calls:
        args = dict(arguments or {})
        if name == "get_library_status":
            args.setdefault("floor", 0)
            args.pop("select_seat", None)  # The next call verifies the branch.
        elif name == "find_seat_options":
            args.setdefault("count", 1)
            # Compare effective constraints and mode against the observation below.
            args.pop("preview_only", None)
            args.pop("required", None)
        normalized.append([name, args])
    if unordered:
        return sorted(normalized, key=lambda call: json.dumps(call, sort_keys=True))
    return normalized


def selection_matches(case, events):
    expected = case.get("selection")
    if not expected:
        return True
    observations = [e["observation"] for e in events if e.get("tool") == "find_seat_options"]
    if len(observations) != 1 or not isinstance(observations[0], dict):
        return False
    obs = observations[0]
    conditions = obs.get("conditions", {})
    return (obs.get("mode") == expected["mode"]
            and conditions.get("adjacent") == expected["adjacent"]
            and sorted(conditions.get("required", [])) == sorted(expected["required"]))


def matches_expected(case, calls):
    if case.get("allow_retry"):
        unique = []
        for call in calls:
            if call not in unique:
                unique.append(call)
        calls = unique
    unordered = case.get("unordered", False)
    candidates = [case["calls"], *case.get("alternatives", [])]
    return any(signature(calls, unordered) == signature(expected, unordered) for expected in candidates)


def run_case(case, model_id, visits=False):
    started = time.monotonic()
    calls, events = [], []
    answer = None
    limited = False
    generation_error = None
    step = 0

    model = create_model(model_id)
    with model.client:
        world = StudentLibrary(DEMO_SEED) if visits else DailySeatSimulator(DEMO_SEED)
        student = token = None
        if visits:
            student, other = list(STUDENTS)[:2]
            token = world.gate(student, student, "enter", "face", companions=[other])["tickets"][student]
        world.seek(case["minute"])
        agent = create_agent(model, DEMO_SEED, BENCHMARK_DATE, "random", world, student, token)
        if case.get("fault"):
            agent.tools[case["fault"]].forward = simulate_timeout
        try:
            for item in agent.run(case["question"], stream=True):
                if isinstance(item, ToolCall):
                    event = {"step": agent.step_number, "call": item.name, "arguments": item.arguments}
                    events.append(event)
                    if item.name != "final_answer":
                        calls.append([item.name, item.arguments])
                elif isinstance(item, ToolOutput) and not item.is_final_answer:
                    events.append({
                        "step": agent.step_number,
                        "tool": item.tool_call.name,
                        "observation": observation_value(item.observation),
                    })
                elif isinstance(item, ActionStep) and item.step_number > step:
                    step = item.step_number
                    if item.error:
                        events.append({"step": step, "error": str(item.error)})
                elif isinstance(item, FinalAnswerStep):
                    answer = str(item.output)
                    limited = isinstance(agent.memory.steps[-1].error, AgentMaxStepsError)
        except AgentGenerationError as error:
            generation_error = str(error)

    snapshot = world.snapshot()
    assigned = len(snapshot["assignments"]) if visits else snapshot["assigned"]
    return {
        "visits": visits,
        "id": case["id"],
        "minute": case["minute"],
        "rounds": step if calls else 0,
        "assigned": assigned,
        "question": case["question"],
        "model": model_id,
        "seed": DEMO_SEED,
        "date": BENCHMARK_DATE.isoformat(),
        "seconds": round(time.monotonic() - started, 2),
        "calls_ok": matches_expected(case, calls) and selection_matches(case, events) and generation_error is None,
        "calls": calls,
        "events": events,
        "answer": answer,
        "answer_ok": bool(answer and all(word in answer for word in case["contains"])
                          and assigned == case.get("assigned", 0)
                          and not limited and not generation_error),
        "step_limit": limited,
        "generation_error": generation_error,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--visits", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cases = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    with args.output.open("x", encoding="utf-8") as output:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [pool.submit(run_case, case, args.model, args.visits) for case in cases]
            for completed in as_completed(futures):
                result = completed.result()
                output.write(json.dumps(result, ensure_ascii=False) + "\n")
                output.flush()
                verdict = "调用通过" if result["calls_ok"] else "调用未通过"
                print(f'{result["id"]} {verdict} {result["seconds"]:.2f}s', flush=True)


if __name__ == "__main__":
    main()
