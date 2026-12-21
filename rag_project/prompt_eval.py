import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path

from model_api import MAX_TOKENS, DeepSeek, ModelError
from qa import PROMPT, answer_question, numbered_parts, parse_answer
from retrieval import active_generation
from sources import ARTIFACTS, PROJECT


class FixedRetrieval:
    def __init__(self, chunks):
        self.chunks = chunks

    def search(self, question):
        return self.chunks, []


class FixtureService:
    def __init__(self, answer):
        self.answer = answer

    def generate(self, system_prompt, payload, max_tokens=MAX_TOKENS):
        return json.dumps(self.answer, ensure_ascii=False), "stop", "fixture", None


def load_cases():
    generation = active_generation()
    index = json.loads((ARTIFACTS / generation / "lectures.json").read_text(encoding="utf-8"))
    chunks = {chunk["id"]: chunk for chunk in index["chunks"]}
    cases = json.loads((PROJECT / "prompt_cases.json").read_text(encoding="utf-8"))
    return generation, [(case, [chunks[key] for key in case["evidence"]]) for case in cases]


def offline_fixtures(cases):
    samples = []
    for case, chunks in cases:
        result = answer_question(case["question"], FixtureService(case["fixture"]), FixedRetrieval(chunks))
        assert all(result[field] == value for field, value in case["fixture"].items()), case["id"]
        samples.append({"id": case["id"], "question": case["question"], "result": result})
    return samples


def run_online(cases, baseline_prompt, output, generation):
    service = DeepSeek()
    with output.open("x", encoding="utf-8") as file:
        for case, chunks in cases:
            evidence = [{"id": f"E{i}", "section": chunk["section"], "text": chunk["text"]}
                        for i, chunk in enumerate(chunks, 1)]
            payload = {"mode": "rag", "question": case["question"], "evidence": evidence}
            part_ids = numbered_parts(case["question"])
            if part_ids:
                payload["part_ids"] = part_ids
            evidence_ids = {item["id"] for item in evidence}
            expected_status = case["fixture"]["status"]
            for label, prompt in (("old", baseline_prompt), ("new", PROMPT)):
                version = hashlib.sha256(prompt.encode()).hexdigest()[:12]
                content, finish_reason, model, usage = service.generate(prompt, payload)
                row = {"id": case["id"], "kind": case["kind"], "group": label,
                       "model": model, "prompt_version": version, "index_generation": generation,
                       "evidence_chunk_ids": case["evidence"], "max_tokens": MAX_TOKENS,
                       "finish_reason": finish_reason, "usage": usage, "raw": content,
                       "rubric": case["rubric"], "expected_status": expected_status}
                try:
                    if finish_reason != "stop":
                        raise ValueError(f"生成未正常结束：{finish_reason}")
                    parsed = parse_answer(content, evidence_ids, "rag")
                    row["parsed"] = parsed
                    row["status_match"] = parsed["status"] == expected_status
                    if part_ids:
                        row["parts_match"] = [part["id"] for part in parsed.get("parts", [])] == part_ids
                except ValueError as exc:
                    row["validation_error"] = str(exc)
                file.write(json.dumps(row, ensure_ascii=False) + "\n")
                file.flush()
                print(f"{case['id']} {label}: {row.get('parsed', {}).get('status', '未通过校验')}", flush=True)


def main():
    parser = argparse.ArgumentParser(description="用固定讲义证据初测课程答疑 Prompt")
    parser.add_argument("--baseline-prompt", type=Path, help="提供旧 Prompt 进行真实 DeepSeek 对照")
    parser.add_argument("--case", action="append", help="筛选用例，可重复指定题号")
    parser.add_argument("--output", type=Path, help="保存联调 JSON 或真实对照 JSONL")
    args = parser.parse_args()
    generation, cases = load_cases()
    if args.case:
        known_ids = {case["id"] for case, _ in cases}
        unknown_ids = set(args.case) - known_ids
        if unknown_ids:
            parser.error(f"未知用例：{', '.join(sorted(unknown_ids))}")
        cases = [(case, chunks) for case, chunks in cases if case["id"] in args.case]
    samples = offline_fixtures(cases)
    print(f"{len(samples)} 个固定样例通过答疑入口和 JSON 校验。", flush=True)
    if args.baseline_prompt is None:
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8") as file:
                json.dump(samples, file, ensure_ascii=False, indent=2)
                file.write("\n")
        return

    baseline = args.baseline_prompt.read_text(encoding="utf-8")
    if baseline.strip() == PROMPT.strip():
        parser.error("旧 Prompt 与当前 Prompt 一致。")
    output = args.output or PROJECT / "results" / f"prompt-ab-{datetime.now():%Y%m%d-%H%M%S-%f}.jsonl"
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        run_online(cases, baseline, output, generation)
    except ModelError as exc:
        parser.exit(1, f"DeepSeek 对照中止：{exc}\n")
    print(output)


if __name__ == "__main__":
    main()
