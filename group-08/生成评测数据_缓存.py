"""与课件放在一起运行。题目.txt 每行一个问题，共 15 行。"""
from pathlib import Path
from time import perf_counter
from getpass import getpass
import hashlib
import json
import os
from answer_prompt import PROMPT, ANSWER_MODEL, EFFORT
from lecture_cache import load_course, signature

ROOT = Path(__file__).resolve().parent
SIZE = 600
MODEL = ANSWER_MODEL
EMBED = "BAAI/bge-small-zh-v1.5"
RERANK = "BAAI/bge-reranker-base"
GENERATION_ID = hashlib.sha256((MODEL + "\n" + EFFORT + "\n" + PROMPT).encode()).hexdigest()


def save(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)


def retrieve(folder, questions):
    from sentence_transformers import CrossEncoder

    rows, encoder, index = load_course(folder, SIZE, EMBED)
    chunks = [(r["source"], r["page"], r["text"]) for r in rows]
    if len(chunks) < 20:
        raise SystemExit("四组评测至少需要 20 个文本块，请检查课件。")
    reranker = CrossEncoder(RERANK, device="cpu")
    cases = []
    for number, question in enumerate(questions, 1):
        query = "为这个句子生成表示以用于检索相关文章：" + question
        vector = encoder.encode([query], normalize_embeddings=True)
        groups = {}
        for group, k in [("A", 3), ("B", 20)]:
            ids = index.search(vector, min(k, len(chunks)))[1][0].tolist()
            groups[group] = ids
        scores = reranker.predict([(question, chunks[i][2]) for i in ids], show_progress_bar=False)
        ranks = sorted(range(len(ids)), key=lambda i: scores[i], reverse=True)
        for group, limit in (("C", 3), ("D", 7)):
            groups[group] = [ids[i] for i in ranks[:limit]]
        for group, selected in groups.items():
            refs = []
            for pos in selected:
                name, page, text = chunks[pos]
                original = ids.index(pos) + 1 if pos in ids else selected.index(pos) + 1
                refs.append(dict(name=name, page=page, text=text, rank=original))
            cases.append(dict(question=question, group=group, refs=refs))
        print(f"本地检索 {number}/15", flush=True)
    return cases


def generate(client, case):
    excerpts = [
        f"[{i}] {r['name']} · 第 {r['page']} 页\n{r['text']}"
        for i, r in enumerate(case["refs"], 1)
    ]
    start = perf_counter()
    response = client.responses.create(
        model=MODEL, instructions=PROMPT, reasoning={"effort": EFFORT},
        input=f"学生问题：{case['question']}\n\n课件摘录：\n" + "\n\n".join(excerpts),
    )
    if response.status != "completed" or not response.output_text.strip():
        raise RuntimeError("未收到完整回答")
    return dict(generation_id=GENERATION_ID, answer=response.output_text, api_seconds=round(perf_counter()-start, 3),
                tokens_in=response.usage.input_tokens, tokens_out=response.usage.output_tokens)



def reuse_answers(cases):
    # 只复用同一问题、同一组、相同顺序与内容的原文所生成的回答。
    missing = {(c["question"], c["group"]): c for c in cases}
    for path in sorted(ROOT.glob("评测-*/进度.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            saved = json.loads(path.read_text(encoding="utf8"))
        except (OSError, ValueError):
            continue
        if not isinstance(saved, list):
            continue
        for row in saved:
            if not isinstance(row, dict) or not row.get("answer"):
                continue
            key = row.get("question"), row.get("group")
            case = missing.get(key)
            if case and row.get("generation_id") == GENERATION_ID and row.get("refs") == case["refs"]:
                for field in ("generation_id", "answer", "api_seconds", "tokens_in", "tokens_out"):
                    if field in row:
                        case[field] = row[field]
                del missing[key]


def main():
    source = ROOT / "题目.txt"
    extra = ROOT / "新题15道.txt"
    if extra.exists():
        choice = input("选择题库：1 题目.txt，2 新题15道.txt（回车选 1）：").strip()
        if choice == "2":
            source = extra
        elif choice not in ("", "1"):
            raise SystemExit("请输入 1 或 2。")
    print("当前题库：", source)
    if not source.exists():
        source.touch()
        raise SystemExit("已创建题目.txt，请填写 15 道题，每行一道，然后重新运行。")
    questions = [q.strip() for q in source.read_text(encoding="utf-8-sig").splitlines() if q.strip()]
    if len(questions) != 15 or len(set(questions)) != 15:
        raise SystemExit("请填写 15 道不同的问题，每行一道。")
    digest = hashlib.sha256(Path(__file__).read_bytes() + source.read_bytes())
    digest.update(GENERATION_ID.encode())
    digest.update(signature(ROOT, SIZE, EMBED))
    folder = ROOT / ("评测-" + digest.hexdigest()[:12])
    folder.mkdir(exist_ok=True)
    cache = folder / "进度.json"
    lock = folder / "运行.lock"
    if lock.exists():
        raise SystemExit(f"已有任务运行。若曾强制停止，请先确认程序已退出，再删除 {lock}")
    lock.touch(exist_ok=False)
    try:
        if cache.exists():
            cases = json.loads(cache.read_text(encoding="utf8"))
        else:
            cases = retrieve(ROOT, questions)
            reuse_answers(cases)
            save(cache, cases)
        remaining = [c for c in cases if not c.get("answer")]
        print(f"已完成或复用 {len(cases)-len(remaining)}/60 份回答。")
        if remaining:
            if input(f"将使用 {MODEL}，向 OpenAI 发送问题和课件摘录，调用 {len(remaining)} 次付费 API。输入 y 继续：").strip().lower() != "y":
                return
            from openai import OpenAI
            key = os.getenv("OPENAI_API_KEY") or getpass("输入 API 密钥：").strip()
            client = OpenAI(api_key=key, max_retries=0, timeout=120)
            for i, case in enumerate(remaining, 1):
                print(f"生成回答 {i}/{len(remaining)} · {case['group']} 组", flush=True)
                try:
                    case.update(generate(client, case))
                except Exception as exc:
                    raise SystemExit(f"{type(exc).__name__}，HTTP {getattr(exc,'status_code','未知')}。修复后重跑自动续测。") from None
                save(cache, cases)
        data = []
        for i in range(0,len(cases),4):
            batch = cases[i:i+4]
            data.append(dict(q=batch[0]["question"], answers=[c["answer"] for c in batch],
                             refs=[c["refs"] for c in batch]))
        save(folder / "导入评测.json", data)
        print("请在评测网页导入", folder / "导入评测.json")
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
