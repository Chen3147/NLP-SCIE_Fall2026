from answer_prompt import PROMPT, ANSWER_MODEL, EFFORT
from pathlib import Path
from openai import OpenAI
from lecture_cache import load_course
from sentence_transformers import CrossEncoder

DEBUG = True  # True为实验模式，False为展示模式


chunks, model, index = load_course(Path(__file__).resolve().parent)


# 三、输入问题，找到最相似的 20 段，再按编号取回原文和页码。
print("正在加载重排序模型……")
reranker = CrossEncoder("BAAI/bge-reranker-base", device="cpu")
while True:
    question = input("\n请输入问题（直接按回车退出）：").strip()
    if not question:
        break

    query = "为这个句子生成表示以用于检索相关文章：" + question
    query_vector = model.encode([query], normalize_embeddings=True)
    count = min(20, len(chunks))
    scores, indices = index.search(query_vector, count)

    candidates = indices[0].tolist()
    pairs = [(question, chunks[pos]["text"]) for pos in candidates]
    rerank_scores = reranker.predict(pairs, show_progress_bar=False)

    # 按新分数从高到低排列，同时保留每段在 FAISS 里的原排名
    ranked = sorted(
        enumerate(rerank_scores),
        key=lambda item: item[1],
        reverse=True,
    )

    excerpts = []
    for new_rank, (old_index, score) in enumerate(ranked[:3], start=1):
        chunk = chunks[candidates[old_index]]
        source = f"[{new_rank}] {chunk['source']} · 第 {chunk['page']} 页"
        excerpt = f"{source}\n{chunk['text']}"
        excerpts.append(excerpt)
        if DEBUG:
            print(f"\n{source}（原排名 {old_index + 1}）")
            print(chunk["text"])

    print("\n正在根据课件生成回答……")
    client = OpenAI()
    response = client.responses.create(
        model=ANSWER_MODEL,
        instructions=PROMPT, reasoning={"effort": EFFORT},
        input=f"学生问题：{question}\n\n课件摘录：\n" + "\n\n".join(excerpts),
    )
    print("\n机器人回答：")
    print(response.output_text)