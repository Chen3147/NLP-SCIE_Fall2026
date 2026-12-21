from answer_prompt import PROMPT, ANSWER_MODEL, EFFORT
from pathlib import Path
from openai import OpenAI
from lecture_cache import load_course

DEBUG = False  # True为实验模式，False为展示模式


chunks, model, index = load_course(Path(__file__).resolve().parent)


# 三、输入问题，找到最相似的 20 段，再按编号取回原文和页码。
while True:
    question = input("\n请输入问题（直接按回车退出）：").strip()
    if not question:
        break

    query = "为这个句子生成表示以用于检索相关文章：" + question
    query_vector = model.encode([query], normalize_embeddings=True)
    count = min(20, len(chunks))
    scores, indices = index.search(query_vector, count)


    excerpts = []
    for rank, position in enumerate(indices[0], start=1):
        chunk = chunks[position]
        source = f"[{rank}] {chunk['source']} · 第 {chunk['page']} 页"
        excerpt = f"{source}\n{chunk['text']}"
        excerpts.append(excerpt)
        if DEBUG:
            print("\n" + excerpt)

    print("\n正在根据课件生成回答……")
    client = OpenAI()
    response = client.responses.create(
        model=ANSWER_MODEL,
        instructions=PROMPT, reasoning={"effort": EFFORT},
        input=f"学生问题：{question}\n\n课件摘录：\n" + "\n\n".join(excerpts),
    )
    print("\n机器人回答：")
    print(response.output_text)