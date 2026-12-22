"""In-memory course index with sparse TF-IDF and an optional dense vector index.

The dense path calls the local Ollama embedding API. If that model is absent
or the request fails, the index falls back to the sparse retriever so offline
use and tests do not depend on the embedding runtime.
"""
import math
import re
import unicodedata
from collections import Counter
from pathlib import Path

from . import embeddings

DOCUMENTS = Path(__file__).parent / "documents"
SAMPLE = "NLP入门示例讲义.md"
MODES = ("tfidf", "dense", "hybrid")


def chunks(path):
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        for page_number, page in enumerate(PdfReader(path).pages, 1):
            yield f"第 {page_number} 页", page.extract_text() or ""
    else:
        heading, lines = "正文", []
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if re.match(r"^#{1,6}\s", line):
                if lines:
                    yield heading, "\n".join(lines)
                heading, lines = line.lstrip("# ").strip(), []
            else:
                lines.append(line)
        yield heading, "\n".join(lines)


def tokenize(text):
    text = unicodedata.normalize("NFKC", text).lower()
    for word in re.findall(r"[a-z][a-z0-9-]*|[\u4e00-\u9fff]+", text):
        if word.isascii():
            yield word
            if "-" in word:
                yield from word.split("-")
        else:
            for size in (2, 3):
                for i in range(len(word)-size+1):
                    yield word[i:i+size]


class CourseIndex:
    def __init__(self, directory=DOCUMENTS, *, mode="tfidf", chunk_size=560, overlap=80,
                 embed_model=None):
        self.docs, self.warnings = [], []
        counts, df = [], Counter()
        step = max(1, chunk_size - overlap)
        for path in sorted(directory.iterdir()):
            if path.suffix.lower() not in (".pdf", ".md", ".txt"):
                continue
            before = len(counts)
            try:
                for section, body in chunks(path):
                    body = body.strip()
                    for start in range(0, len(body), step):
                        text = body[start:start+chunk_size]
                        self.docs.append(dict(source=path.name, section=section, text=text))
                        tokens = Counter(tokenize((section + " ") * 2 + text))
                        counts.append(tokens)
                        df.update(tokens.keys())
                        if start + chunk_size >= len(body):
                            break
            except Exception as exc:
                self.warnings.append(f"{path.name} 无法完整读取 ({type(exc).__name__})")
            if len(counts) == before:
                self.warnings.append(f"{path.name} 没有可检索的文本")
        self.idf = {t: math.log((1 + len(counts))/(1 + n)) + 1 for t, n in df.items()}
        self.vectors = [self.vector(c) for c in counts]
        self.chunk_size, self.overlap = chunk_size, overlap
        self.embed_model = embed_model or embeddings.EMBED_MODEL
        self.mode = mode if mode in MODES else "tfidf"
        self.dense_vectors = []
        self.has_dense = False
        if self.mode in {"dense", "hybrid"}:
            if not embeddings.available(self.embed_model):
                self.warnings.append("向量模型不可用，已回退 TF-IDF")
                self.mode = "tfidf"
            else:
                try:
                    texts = [f"{doc['section']} {doc['text']}" for doc in self.docs]
                    self.dense_vectors = [
                        embeddings.normalize(vector)
                        for vector in embeddings.embed_texts(texts, model=self.embed_model)
                    ]
                    self.has_dense = True
                except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                    self.warnings.append(f"向量检索不可用，已回退 TF-IDF ({type(exc).__name__})")
                    self.mode = "tfidf"

    def vector(self, counts):
        weights = {t: (1 + math.log(n)) * self.idf.get(t, 2.0) for t, n in counts.items()}
        norm = math.sqrt(sum(w*w for w in weights.values())) or 1
        return {t: w/norm for t, w in weights.items()}

    def _tfidf_scores(self, question):
        term = re.sub(r"请问|讲义里|什么是|是什么|怎么工作|如何工作|如何计算|怎么计算|能否|解释一下|帮我|请解释|课程问答|介绍一下|讲讲|怎么理解|原理|的区别", " ", question)
        query = self.vector(Counter(tokenize(term)))
        scores = []
        for doc, vec in zip(self.docs, self.vectors):
            if len(query) >= 4 and len(query.keys() & vec.keys()) == 1 and not any(
                    t.isascii() or len(t) > 2 for t in query.keys() & vec.keys()):
                scores.append(0.0)
                continue
            score = sum(w*vec.get(t, 0) for t, w in query.items())
            if set(query).intersection(tokenize(doc["section"])):
                score += (1 - score) * min(0.08, score * .45)
            scores.append(score)
        return scores

    def _dense_scores(self, question):
        if not self.has_dense:
            return None
        try:
            query = embeddings.normalize(
                embeddings.embed_texts([question], model=self.embed_model)[0])
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            self.warnings.append(f"向量查询不可用，已回退 TF-IDF ({type(exc).__name__})")
            self.has_dense = False
            self.mode = "tfidf"
            return None
        return [embeddings.cosine(query, vector) for vector in self.dense_vectors]

    def rank(self, question, mode=None):
        """Return every chunk with raw and normalized scores; search() applies gates."""
        use = mode or self.mode
        if use not in MODES:
            use = "tfidf"
        sparse = self._tfidf_scores(question)
        dense = self._dense_scores(question) if use != "tfidf" else None
        if use != "tfidf" and dense is None:
            use = "tfidf"
        if use == "tfidf":
            rows = [(score, None, score) for score in sparse]
        elif use == "dense":
            rows = [(value, value, sparse[i]) for i, value in enumerate(dense)]
        else:
            top_dense = max(dense) or 1.0
            top_sparse = max(sparse) or 1.0
            rows = [
                (0.7 * (dense[i] / top_dense) + 0.3 * (sparse[i] / top_sparse),
                 dense[i], sparse[i])
                for i in range(len(self.docs))
            ]
        ranked = [
            dict(**doc, score=round(row[0], 4),
                 dense=round(row[1], 4) if row[1] is not None else None,
                 tfidf=round(row[2], 4), mode=use)
            for doc, row in zip(self.docs, rows)
        ]
        ranked.sort(key=lambda doc: doc["score"], reverse=True)
        return ranked

    def search(self, question, k=3, mode=None):
        use = mode or self.mode
        if use != "tfidf" and not self.has_dense:
            use = "tfidf"
        ranked = self.rank(question, use)
        if ranked and ranked[0]["mode"] == "tfidf":
            use = "tfidf"
        if use == "tfidf":
            ranked = [doc for doc in ranked if doc["score"] >= .065]
            if not ranked:
                return []
            return [doc for doc in ranked[:k] if doc["score"] >= ranked[0]["score"] * .5]
        # Hybrid keeps strong dense paraphrases, but an unrelated question must
        # not reach generation solely because every vector has some cosine score.
        # Dense alone is a comparison baseline with its own stricter floor.
        if use == "dense":
            ranked = [doc for doc in ranked if doc["dense"] >= .50]
        else:
            ranked = [doc for doc in ranked if doc["dense"] >= .50 or doc["tfidf"] >= .065]
        if not ranked:
            return []
        top = ranked[0]["dense"]
        return [doc for doc in ranked[:k]
                if doc["dense"] >= top * .5 or (use == "hybrid" and doc["tfidf"] >= .065)]


def citation(doc):
    return f"《{doc['source']}》 · {doc['section']}"
