import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from model_api import DeepSeek, ModelError
from qa import PROMPT_VERSION, answer_question
from retrieval import PRIMARY_LIMIT, Retriever
from sources import PROJECT, compact


class FixedRetrieval:
    def __init__(self, primary, supplementary):
        self.primary = primary
        self.supplementary = supplementary

    def search(self, _question):
        return self.primary, self.supplementary


def covers(check, evidence):
    markers = check.get("text_contains", [])
    return any(
        all(chunk_id in evidence for chunk_id in group)
        and all(any(compact(marker) in compact(evidence[chunk_id]["text"]) for chunk_id in group)
                for marker in markers)
        for group in check["alternatives"]
    )


def run_case(arm, case, retrieval, service):
    primary, supplementary = retrieval.search(case["question"])
    chunks = [*primary, *supplementary]
    available = {chunk["id"]: chunk for chunk in chunks}
    checks = case["checks"]
    result = dict(
        arm=arm, case=case["id"], primary=[chunk["id"] for chunk in primary],
        supplementary=[chunk["id"] for chunk in supplementary],
        retrieved=[dict(role=check["role"], found=covers(check, available)) for check in checks],
    )
    if service is not None:
        try:
            answer = answer_question(case["question"], service, FixedRetrieval(primary, supplementary))
        except ModelError as exc:
            return {**result, "status": "error", "error": str(exc)}
        citations = [
            {**citation, "chunk": answer["evidence"][citation["evidence_id"]]["id"]}
            for citation in answer["citations"]
        ]
        cited = {citation["chunk"]: available[citation["chunk"]] for citation in citations}
        result.update(
            status=answer["status"], model=answer["model"], answer=answer["answer"],
            reason=answer["reason"], parts=answer.get("parts"), citations=citations,
            cited=[dict(role=check["role"], found=covers(check, cited)) for check in checks],
            attempts=len(answer["attempts"]),
        )
    return result


def main():
    parser = argparse.ArgumentParser(description="比较 PR #4、仅校订、校订并使用知识树")
    parser.add_argument("--baseline", required=True, help="未校订索引的 generation")
    parser.add_argument("--corrected", required=True, help="校订索引的 generation")
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cases = json.loads((PROJECT / "benchmarks/ppt_cases.json").read_text(encoding="utf-8"))
    baseline = Retriever(args.baseline, expanded_concepts=False)
    corrected = Retriever(args.corrected, expanded_concepts=False)
    expanded = Retriever(args.corrected, expanded_concepts=True)
    if baseline.generation == corrected.generation or any(c.get("correction") for c in baseline.chunks):
        parser.error("基线必须使用未校订的索引")
    service = DeepSeek() if args.online else None
    tasks = []
    for case in cases:
        for arm, retriever in (("pr4", baseline), ("corrected", corrected), ("expanded", expanded)):
            retrieval = FixedRetrieval(*retriever.search(case["question"]))
            tasks.append((arm, case, retrieval, service))
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda task: run_case(*task), tasks))
    report = dict(
        prompt_version=PROMPT_VERSION, baseline_generation=baseline.generation,
        corrected_generation=corrected.generation, primary_limit=PRIMARY_LIMIT,
        supplementary_limit=2, online=args.online, results=results,
    )
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(results)} 份对照记录 → {args.output}")


if __name__ == "__main__":
    main()
