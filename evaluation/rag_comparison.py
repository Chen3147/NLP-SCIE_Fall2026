"""Compare sparse, dense and hybrid RAG; also compare chunk sizes and no-retrieval answers.

Run from the project directory:
    .venv\\Scripts\\python.exe -X utf8 -B evaluation/rag_comparison.py --output evaluation/rag-comparison.json
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from learning.courses import COURSES
from learning.evidence import answer_from_evidence
from learning import ollama_client
from rag.retrieval import DOCUMENTS, CourseIndex
from run_agent import DEFAULT_MODEL

CASES = Path(__file__).with_name("rag_cases.json")
REFUSAL = re.compile(r"没有足够依据|不知道|无法回答|无法确定|不清楚|不能回答|无法提供|没有.*资料")
NO_RETRIEVAL_PROMPT = (
    "你是课程学习助手。只根据你已有的知识用不超过两句话回答，不要编造出处，不要假装查过课程资料。"
    "不确定或不知道就明确说不知道。只输出 answer 字段，不写引用。"
)


def directory(course):
    return DOCUMENTS if course == "nlp" else DOCUMENTS / course


def index_for(course, mode="hybrid", chunk_size=560, overlap=80):
    index = CourseIndex(directory(course), mode=mode, chunk_size=chunk_size, overlap=overlap)
    if mode in {"dense", "hybrid"} and not index.has_dense:
        raise RuntimeError(f"embedding model unavailable for {course}: {index.warnings}")
    return index


def search_metrics(docs, expected):
    """Recall is measured on what the retriever actually returns after its gate."""
    rank = next((i + 1 for i, doc in enumerate(docs) if expected in doc["section"]), None)
    return {"rank": rank, "returned": len(docs), "recall1": bool(rank and rank <= 1),
            "recall3": bool(rank and rank <= 3), "mrr": round(1 / rank, 4) if rank else 0.0}


def summarize_retrieval(rows):
    result = {}
    for mode in ("tfidf", "dense", "hybrid"):
        chosen = [row for row in rows if row["mode"] == mode]
        result[mode] = {
            "n": len(chosen),
            "recall1": round(sum(row["recall1"] for row in chosen) / len(chosen), 3),
            "recall3": round(sum(row["recall3"] for row in chosen) / len(chosen), 3),
            "mrr": round(sum(row["mrr"] for row in chosen) / len(chosen), 3),
        }
    return result


def answer_body(answer):
    return answer.split("\n\n出处 · ")[0]


def no_retrieval_answer(question, model):
    for limit in (260, 420):
        try:
            data = ollama_client.request_model(
                NO_RETRIEVAL_PROMPT,
                {"问题": question},
                {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]},
                max_tokens=limit, timeout=60, model=model)
            return data["answer"].strip()
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return "（模型没有返回有效答案）"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    in_scope, out_of_scope = cases["in_scope"], cases["out_of_scope"]
    ollama_client.MODEL = args.model

    indexes = {cid: index_for(cid) for cid in COURSES}
    retrieval = []
    for case in in_scope:
        index = indexes[case["course"]]
        for mode in ("tfidf", "dense", "hybrid"):
            docs = index.search(case["question"], k=3, mode=mode)
            metrics = search_metrics(docs, case["section"])
            retrieval.append({"kind": "retrieval", "course": case["course"],
                              "question": case["question"], "expected_section": case["section"],
                              "mode": mode, **metrics})

    chunk_sizes = {}
    chunk_rows = []
    for size in (240, 560, 800):
        chunk_indexes = {cid: index_for(cid, chunk_size=size, overlap=80) for cid in COURSES}
        for case in in_scope:
            docs = chunk_indexes[case["course"]].search(case["question"], k=3, mode="hybrid")
            metrics = search_metrics(docs, case["section"])
            chunk_rows.append({"kind": "chunk", "chunk_size": size, "course": case["course"],
                               "question": case["question"], "expected_section": case["section"],
                               **metrics})
        chosen = [row for row in chunk_rows if row["chunk_size"] == size]
        chunk_sizes[str(size)] = {
            "n": len(chosen),
            "recall1": round(sum(row["recall1"] for row in chosen) / len(chosen), 3),
            "recall3": round(sum(row["recall3"] for row in chosen) / len(chosen), 3),
            "mrr": round(sum(row["mrr"] for row in chosen) / len(chosen), 3),
        }

    answer_cases = [case for case in in_scope if case.get("answer")]
    answer_rows = []
    for case in answer_cases:
        index = indexes[case["course"]]
        expected_source = COURSES[case["course"]]["source"]
        for mode in ("none", "tfidf", "dense", "hybrid"):
            if mode == "none":
                answer, sources = no_retrieval_answer(case["question"], args.model), []
            else:
                docs = index.search(case["question"], k=3, mode=mode)
                answer, sources = answer_from_evidence(case["question"], docs, True)
            answer_rows.append({
                "kind": "answer", "scope": "in", "course": case["course"],
                "question": case["question"], "mode": mode, "answer": answer,
                "sources": [{"source": doc["source"], "section": doc["section"]} for doc in sources],
                "refused": bool(REFUSAL.search(answer)),
                "keywords_ok": any(word.lower() in answer_body(answer).lower() for word in case["keywords"]),
                "citation_ok": bool(sources) and any(
                    expected_source == doc["source"] and case["section"] in doc["section"]
                    for doc in sources),
            })
    for case in out_of_scope:
        index = indexes[case["course"]]
        for mode in ("none", "tfidf", "dense", "hybrid"):
            if mode == "none":
                answer, sources = no_retrieval_answer(case["question"], args.model), []
            else:
                docs = index.search(case["question"], k=3, mode=mode)
                answer, sources = answer_from_evidence(case["question"], docs, True)
            answer_rows.append({
                "kind": "answer", "scope": "out", "course": case["course"],
                "question": case["question"], "mode": mode, "answer": answer,
                "sources": [{"source": doc["source"], "section": doc["section"]} for doc in sources],
                "refused": bool(REFUSAL.search(answer)),
                "keywords_ok": None,
                "citation_ok": False,
            })

    answer_summary = {}
    for mode in ("none", "tfidf", "dense", "hybrid"):
        rows = [row for row in answer_rows if row["mode"] == mode]
        inside = [row for row in rows if row["scope"] == "in"]
        outside = [row for row in rows if row["scope"] == "out"]
        answer_summary[mode] = {
            "n_in": len(inside), "n_out": len(outside),
            "keywords_ok": round(sum(row["keywords_ok"] for row in inside) / len(inside), 3),
            "citation_ok": round(sum(row["citation_ok"] for row in inside) / len(inside), 3),
            "refused_in": round(sum(row["refused"] for row in inside) / len(inside), 3),
            "refused_out": round(sum(row["refused"] for row in outside) / len(outside), 3),
        }

    result = {
        "model": args.model,
        "embedding_model": next(iter(indexes.values())).embed_model,
        "default_chunk": {"size": 560, "overlap": 80},
        "retrieval": summarize_retrieval(retrieval),
        "chunk_sizes": chunk_sizes,
        "answers": answer_summary,
        "records": retrieval + chunk_rows + answer_rows,
    }
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("retrieval", json.dumps(result["retrieval"], ensure_ascii=False))
    print("chunk_sizes", json.dumps(result["chunk_sizes"], ensure_ascii=False))
    print("answers", json.dumps(result["answers"], ensure_ascii=False))
    print("saved", args.output)


if __name__ == "__main__":
    main()
