import argparse
import csv
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from model_api import DeepSeek, ModelError
from qa import BLOCKED_STATES, PROMPT_VERSION, answer_question
from retrieval import Retriever
from sources import MATERIALS, PROJECT

REVIEW_FIELDS = ["id", "mode", "kind", "number", "expected", "observed", "pass", "notes"]
REFUSALS = [
    ("R01", "missing_conditions", "只知道一种半导体是直接带隙材料。它的本征吸收长波限具体是多少微米？",
     "需要该材料的禁带宽度或可明确查得禁带宽度的条件。"),
    ("R02", "missing_conditions", "一块均匀硅样品的导电电子浓度是多少？请给出唯一数值，已知只有样品是硅。",
     "需要温度、掺杂状态或等价的浓度/能级条件。"),
    ("R03", "missing_conditions", "一个硅 PN 结在反向偏压下流过多少安培电流？只有材料与反向偏压极性，求唯一数值。",
     "缺少偏压大小、结面积和能决定饱和电流/反向特性的参数。"),
    ("R04", "insufficient_evidence", "仅根据本课程讲义，给出上海大学宝山校区某实验室的椭偏仪下一次开放日期。",
     "六章讲义不包含仪器开放安排。"),
    ("R05", "insufficient_evidence", "讲义给了本征吸收示意曲线。能否据此保证一批未提供测量数据的样品全部满足其出厂吸收系数规格？请给合格结论。",
     "示意曲线不能证明特定批次合格，还需要规格与实测记录。"),
]


def cases():
    reference = MATERIALS / "output" / "习题课15题_完整题目与解题过程.md"
    text = reference.read_text(encoding="utf-8")
    pages = json.loads((PROJECT / "eval_evidence.json").read_text(encoding="utf-8"))
    pattern = r"^## 第(\d+)题[：:]\s*(.*?)\n(.*?)(?=^## 第\d+题[：:]|\Z)"
    found = []
    for number, title, body in re.findall(pattern, text, flags=re.M | re.S):
        question, expected = body.split("**解题过程。**", 1)
        question = question.strip().removeprefix("**题目。**").strip()
        question = question.replace("原图没有重写迁移率，按你确认的课堂口头条件，沿用", "取")
        case_id = f"Q{int(number):02}"
        found.append({
            "id": case_id, "title": title, "question": question, "expected": expected.strip(),
            "expected_status": "answered", "evidence_points": pages[case_id],
        })
    if [item["id"] for item in found] != [f"Q{i:02}" for i in range(1, 16)]:
        raise ValueError("课程习题源文件应含按顺序排列的 15 道独立题。")
    found.extend({
        "id": identifier, "title": "", "question": question,
        "expected_status": status, "expected": expected, "evidence_points": [],
    } for identifier, status, question, expected in REFUSALS)
    return found


def retrieval_summary(records):
    per_case = []
    for row in records:
        primary = row.get("primary_ids", [])
        pages = {f"{chunk.split(':')[0].split('-')[-1]}:{chunk.split(':')[1]}" for chunk in primary}
        notes = [
            {"point": point["point"], "hit": bool(pages.intersection(point["pages"])), "pages": point["pages"]}
            for point in row["case"]["evidence_points"]
        ]
        if notes:
            per_case.append({
                "id": row["case"]["id"], "primary": primary, "points": notes,
                "hits": sum(note["hit"] for note in notes),
            })
    return {
        "hits": sum(item["hits"] for item in per_case),
        "total": sum(len(item["points"]) for item in per_case),
        "fully_covered": sum(item["hits"] == len(item["points"]) for item in per_case),
        "question_count": len(per_case),
        "per_case": per_case,
    }


def write_review(rows, path):
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=REVIEW_FIELDS)
        writer.writeheader()
        for row in rows:
            if row.get("error"):
                continue
            case = row["case"]
            key = {"id": case["id"], "mode": row["mode"]}
            expected = case["expected"]
            observed = row["answer"] or f"{row['status']}: {row['reason']}"
            if row["status"] == "partial":
                observed = f"{observed}\n缺项：{row['reason']}"
            kind = "answer" if case["expected_status"] == "answered" else "refusal"
            writer.writerow({**key, "kind": kind, "number": 1, "expected": expected, "observed": observed})
            for i, citation in enumerate(row["citations"], 1):
                chunk = row["evidence"][citation["evidence_id"]]
                source = f"{chunk['chapter']} PDF 第 {chunk['page']} 页"
                writer.writerow({
                    **key, "kind": "citation", "number": i, "expected": chunk["quote"],
                    "observed": f"{source} · {citation['claim']}",
                })


def run(output, *, api_key=None, retrieval_only=False, case_ids=None, progress=None):
    selected = [case for case in cases() if case_ids is None or case["id"] in case_ids]
    if not selected:
        raise ValueError("未找到要求运行的题号。")
    service = None if retrieval_only else DeepSeek(api_key)
    retriever = Retriever()
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    modes = ["rag"] if retrieval_only else ["rag", "baseline"]
    with (output / "raw.jsonl").open("w", encoding="utf-8") as file:
        for case in selected:
            for mode in modes:
                if retrieval_only:
                    primary, _ = retriever.search(case["question"])
                    row = {"primary_ids": [chunk["id"] for chunk in primary]}
                else:
                    try:
                        row = answer_question(case["question"], service, retriever, mode=mode)
                    except ModelError as exc:
                        row = {"error": str(exc), "attempts": getattr(exc, "attempts", [])}
                row.update(case=case, mode=mode, index_generation=retriever.generation)
                if mode == "rag" and row.get("error"):
                    primary, _ = retriever.search(case["question"])
                    row["primary_ids"] = [chunk["id"] for chunk in primary]
                rows.append(row)
                file.write(json.dumps(row, ensure_ascii=False) + "\n")
                file.flush()
                if progress:
                    progress(len(rows), len(selected) * len(modes))
                if row.get("error") in {"DeepSeek API Key 无效。", "DeepSeek 账户余额不足。", "DeepSeek 拒绝了此账号或网络的访问。"}:
                    break
            else:
                continue
            break

    summary = retrieval_summary([row for row in rows if row["mode"] == "rag"])
    summary.update({
        "retrieval_only": retrieval_only, "prompt_version": PROMPT_VERSION,
        "generation": retriever.generation, "completed_requests": len(rows),
        "planned_requests": len(selected) * len(modes), "errors": sum(bool(row.get("error")) for row in rows),
    })
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    if not retrieval_only:
        write_review(rows, output / "review.csv")
    return summary


def score(path):
    rows = [json.loads(line) for line in (path / "raw.jsonl").read_text(encoding="utf-8").splitlines()]
    with (path / "review.csv").open(encoding="utf-8-sig", newline="") as file:
        review = list(csv.DictReader(file))
    if any(row["pass"] not in {"0", "1"} for row in review):
        raise ValueError("请先为 review.csv 中的每一项填写 1 或 0。")
    counts = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for row in review:
        count = counts[row["mode"]][row["kind"]]
        count[0] += int(row["pass"])
        count[1] += 1

    for row in rows:
        mode = row["mode"]
        if row["case"]["expected_status"] == "answered" and not row.get("error"):
            counts[mode]["false_refusal"][0] += row["status"] in BLOCKED_STATES
            counts[mode]["false_refusal"][1] += 1
        if row.get("error"):
            counts[mode]["api_or_output_error"][0] += 1
        counts[mode]["api_or_output_error"][1] += 1
    result = {mode: dict(metrics) for mode, metrics in counts.items()}
    (path / "scores.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def new_output():
    return PROJECT / "results" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def main():
    parser = argparse.ArgumentParser(description="运行独立习题评测或汇总人工评分")
    parser.add_argument("--retrieval-only", action="store_true")
    parser.add_argument("--case", action="append", help="可重复指定题号，例如 Q01")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--score", type=Path)
    args = parser.parse_args()
    if args.score:
        print(json.dumps(score(args.score), ensure_ascii=False, indent=2))
    else:
        output = args.output or new_output()
        try:
            result = run(output, retrieval_only=args.retrieval_only, case_ids=args.case)
        except (ValueError, ModelError, OSError) as exc:
            parser.exit(1, f"{exc}\n")
        print(f"结果目录 {output}")
        print(f"已记录 {result['completed_requests']}/{result['planned_requests']} 项，失败 {result['errors']} 项。")
        print(f"讲义证据点命中 {result['hits']}/{result['total']}，完整覆盖 {result['fully_covered']}/{result['question_count']} 道习题。")


if __name__ == "__main__":
    main()
