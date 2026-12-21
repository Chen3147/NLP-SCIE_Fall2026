"""终端与网页共用的课程检索、重排序和回答生成。"""
import re

from answer_prompt import PROMPT, ANSWER_MODEL, EFFORT


class CourseQA:
    def __init__(self, root, report=print):
        from lecture_cache import load_course
        from sentence_transformers import CrossEncoder

        self.chunks, self.model, self.index = load_course(root)
        report("正在加载重排序模型……")
        self.reranker = CrossEncoder("BAAI/bge-reranker-base", device="cpu")

    def search(self, question):
        query = "为这个句子生成表示以用于检索相关文章：" + question
        vector = self.model.encode([query], normalize_embeddings=True)
        candidates = self.index.search(vector, min(20, len(self.chunks)))[1][0].tolist()
        pairs = [(question, self.chunks[pos]["text"]) for pos in candidates]
        scores = self.reranker.predict(pairs, show_progress_bar=False)
        ranked = sorted(enumerate(scores), key=lambda item: item[1], reverse=True)
        return [
            dict(self.chunks[candidates[old_index]], rank=old_index + 1)
            for old_index, _ in ranked[:7]
        ]


def definition_answer(question, refs):
    """仅处理单独问命名条件且有明确“若…则…称为…”定义的情况。"""
    query = re.sub(r"\s+", "", question).rstrip("？?。")
    question_match = re.fullmatch(
        r"(?:一[个棵种张条组])?(?P<subject>[\u4e00-\u9fffA-Za-z0-9]{1,16}?)"
        r"(?:需要|要|需)?满足(?:哪些|什么)条件[，,]?(?:才)?能(?:被)?称为"
        r"(?P<target>[\u4e00-\u9fffA-Za-z0-9]{2,24})", query
    )
    if not question_match:
        return None

    subject, target = question_match.groups()
    name = re.escape(target)
    pattern = re.compile(
        rf"(?:^|\n)\s*{name}[：:]\s*"
        rf"(?P<sentence>若(?P<body>[^。；！？]{{2,300}}?)[，,]则\s*"
        rf"(?:此|该){re.escape(subject)}称为{name}。)"
    )
    matches = {}
    for ref in refs:
        for match in pattern.finditer(re.sub(r" *\r?\n *", "\n", ref["text"])):
            matches.setdefault(match["sentence"].replace("\n", ""), (match, ref))
    if len(matches) != 1:
        return None

    sentence, (match, ref) = next(iter(matches.items()))
    # 只拆分明确并列的简单条件。涉及选择、嵌套等关系时保留原句。
    body = match["body"].replace("\n", "")
    parts = re.split(r"[，,]并且", body)
    if len(parts) > 1 and not re.search(r"或|若(?!干)|除非|[，,（）()]", "".join(parts)):
        parts[0] = re.sub(rf"^(?:一[个棵种张条组])?{re.escape(subject)}", "", parts[0])
        if all(parts):
            sentence = f"{subject}满足以下条件时称为{target}：\n" + "\n".join(
                f"{n}. {part}。" for n, part in enumerate(parts, 1)
            )
    return f"{sentence}\n\n《{ref['source']}》第 {ref['page']} 页"


def answer(question, refs, api_key=None):
    direct = definition_answer(question, refs)
    if direct:
        return direct, 0.0

    from openai import OpenAI
    excerpts = [f"[{n}] {r['source']} · 第 {r['page']} 页\n{r['text']}"
                for n, r in enumerate(refs, 1)]
    with OpenAI(api_key=api_key, timeout=90, max_retries=0) as client:
        result = client.responses.create(
            model=ANSWER_MODEL, instructions=PROMPT, reasoning={"effort": EFFORT},
            input=f"学生问题：{question}\n\n课件摘录：\n" + "\n\n".join(excerpts))
    if result.status != "completed" or not result.output_text.strip():
        raise ValueError("empty answer")
    # 按标准短上下文单价估算，输出用量已包含推理 token。
    usage = result.usage
    cost = None
    if usage and ANSWER_MODEL == "gpt-6.2-sol":
        cached = getattr(usage.input_tokens_details, "cached_tokens", 0) or 0
        cost = ((usage.input_tokens - cached) * 2 + cached * 0.10
                + usage.output_tokens * 10) / 1_000_000
    return result.output_text, cost
