import json
import re
from collections import defaultdict

from embedding import DIMENSION, MAX_TOKENS, MODEL, REVISION, load_model
from ingest import digest
from lecture_concepts import LectureConcepts
from lecture_corrections import correction_revision

import numpy as np
from sources import ARTIFACTS, LECTURES, PROJECT, compact, load_textbook_concepts, normalized

QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："
TERM = re.compile(r"[\u3400-\u9fff]+|[A-Za-z0-9]+(?:[_./^-][A-Za-z0-9]+)*|[λΔμρτσφϕΩ]+")
SUBSCRIPT = re.compile(r"([A-Za-z])_\{([A-Za-z0-9]+)\}")
PRIMARY_LIMIT = 5


def quote_signature(chunk):
    return " ".join(normalized(chunk["quote"]).split())


def tokens(text):
    text = SUBSCRIPT.sub(r"\1_\2", normalized(text))
    result = []
    for term in TERM.findall(text):
        if "\u3400" <= term[0] <= "\u9fff":
            result.extend(term[i:i + 2] for i in range(max(1, len(term) - 1)))
        else:
            result.append(term.casefold())
    return result


def fuse(semantic, lexical):
    scores = defaultdict(float)
    for ranking in (semantic, lexical):
        for rank, index in enumerate(ranking, 1):
            scores[index] += 1 / (60 + rank)
    semantic_rank = {index: rank for rank, index in enumerate(semantic)}
    return sorted(scores, key=lambda i: (-scores[i], semantic_rank.get(i, len(semantic)), i))


def active_generation():
    try:
        value = (ARTIFACTS / "active").read_text(encoding="ascii").strip()
    except FileNotFoundError as exc:
        raise FileNotFoundError("请先运行 python ingest.py 建立讲义索引。") from exc
    if not re.fullmatch(r"[0-9a-f]{32}", value):
        raise ValueError("索引版本无效，请重新运行 ingest.py。")
    return value


class Retriever:
    concepts = None

    def __init__(self, generation=None, *, expanded_concepts=None):
        import faiss
        from rank_bm25 import BM25Okapi

        directory = ARTIFACTS / (generation or active_generation())
        metadata = json.loads((directory / "lectures.json").read_text(encoding="utf-8"))
        if (metadata["embedding_model"], metadata.get("embedding_revision"), metadata["dimension"]) != (MODEL, REVISION, DIMENSION):
            raise ValueError("向量配置有变更，请重建索引。")
        self.sample = metadata.get("sample", False)
        if metadata["generation"] != directory.name or metadata["sources"].keys() != (set() if self.sample else LECTURES.keys()):
            raise ValueError("索引版本或讲义清单不匹配，请检查索引文件。")
        if not self.sample and any(path.is_file() and digest(path) != metadata["sources"][source]
               for source, path in LECTURES.items()):
            raise ValueError("讲义 PDF 有变更，请重建索引以保证引用正确。")
        self.generation = metadata["generation"]
        self.chunks = metadata["chunks"]
        self.by_id = {chunk["id"]: chunk for chunk in self.chunks}
        revision = metadata.get("correction_revision")
        if revision is not None and revision != correction_revision():
            raise ValueError("讲义校订内容已变更，请运行 ingest.py 重建索引。")
        if expanded_concepts and revision is None and not self.sample:
            raise ValueError("请先用已校订的讲义建立索引，再启用扩展知识树。")
        if (self.sample or revision is not None) and expanded_concepts is not False:
            self.concepts = LectureConcepts(self.by_id)
        self.concept_links = json.loads((PROJECT / "concept_links.json").read_text(encoding="utf-8"))
        self.concept_aliases = {
            concept["id"]: tuple(compact(name) for name in (concept["name"], *concept["aliases"]))
            for concept in load_textbook_concepts()
        }
        self.vector_index = faiss.read_index(str(directory / "lectures.faiss"))
        if self.vector_index.ntotal != len(self.chunks) or self.vector_index.d != DIMENSION:
            raise ValueError("索引与片段清单不匹配，请重建索引。")
        lexical_tokens = [tokens(chunk["text"]) for chunk in self.chunks]
        self.term_sets = [set(entries) for entries in lexical_tokens]
        self.lexical = BM25Okapi(lexical_tokens)
        self.model = load_model(allow_download=True)
        faiss.omp_set_num_threads(1)
        self.by_page = defaultdict(list)
        for chunk in self.chunks:
            self.by_page[chunk["source_id"], chunk["page"]].append(chunk)

    def cover_concept_links(self, question, primary):
        if self.concepts is not None:
            required = self.concepts.required_chunks(question, PRIMARY_LIMIT)
            return self.reserve_evidence(primary, (self.by_id[chunk_id] for chunk_id in required))

        query = compact(question)
        matched = {concept for concept, aliases in self.concept_aliases.items()
                   if any(alias in query for alias in aliases)}
        if len(matched) < 2:
            return primary

        # The relation is metadata. Only its verified, currently indexed lecture chunks enter the answer.
        candidates = (
            self.by_id[chunk_id] for link in self.concept_links
            if link["prerequisite"] in matched and link["next"] in matched
            for chunk_id in link["evidence"].values() if chunk_id in self.by_id
        )
        return self.reserve_evidence(primary, candidates)

    @staticmethod
    def reserve_evidence(primary, candidates):
        anchors = {}
        for chunk in candidates:
            anchors.setdefault(quote_signature(chunk), chunk)
        anchors = dict(list(anchors.items())[:PRIMARY_LIMIT])
        present = {quote_signature(chunk) for chunk in primary}
        missing = [chunk for signature, chunk in anchors.items() if signature not in present]
        if not missing:
            return primary

        keep = {chunk["id"] for chunk in primary if quote_signature(chunk) in anchors}
        unreserved = [chunk["id"] for chunk in primary if chunk["id"] not in keep]
        keep.update(unreserved[:PRIMARY_LIMIT - len(keep) - len(missing)])
        return [chunk for chunk in primary if chunk["id"] in keep] + missing

    def search(self, question, *, trace=None):
        query = QUERY_PREFIX + question
        if len(self.model.tokenizer.encode(query, verbose=False)) > MAX_TOKENS:
            raise ValueError("问题过长，请精简后再试。")
        vector = self.model.encode([query], normalize_embeddings=True, convert_to_numpy=True).astype("float32")
        if not np.isfinite(vector).all():
            raise ValueError("问题向量包含无效数值。")
        similarities, neighbors = self.vector_index.search(vector, 15)
        semantic = [int(index) for index in neighbors[0] if index >= 0]
        query_terms = set(tokens(question))
        scores = self.lexical.get_scores(sorted(query_terms))
        matching = [i for i, terms in enumerate(self.term_sets) if terms & query_terms]
        lexical = sorted(matching, key=lambda i: (-scores[i], i))[:15]

        primary = []
        seen = set()
        ranking = fuse(semantic, lexical)
        for index in ranking:
            chunk = self.chunks[index]
            signature = quote_signature(chunk)
            if signature not in seen:
                primary.append(chunk)
                seen.add(signature)
            if len(primary) == PRIMARY_LIMIT:
                break

        before = primary
        primary = self.cover_concept_links(question, primary)
        selected = {chunk["id"] for chunk in primary}
        supplemental = []
        for chunk in primary[:2]:
            if chunk["part"] == 0:
                adjacent = self.by_page.get((chunk["source_id"], chunk["page"] - 1), [])
                candidates = adjacent[-1:]
            else:
                candidates = []
            if chunk["part"] == chunk["page_parts"] - 1:
                adjacent = self.by_page.get((chunk["source_id"], chunk["page"] + 1), [])
                candidates += adjacent[:1]
            for candidate in candidates:
                if candidate["id"] not in selected and candidate["section"] == chunk["section"]:
                    supplemental.append(candidate)
                    selected.add(candidate["id"])
                    break
        if trace is not None:
            def ids(indices):
                return [self.chunks[i]["id"] for i in indices]

            trace.update(
                semantic=ids(semantic), lexical=ids(lexical), fused=ids(ranking),
                similarity=[float(x) for x in similarities[0][:len(semantic)]],
                bm25=[float(scores[i]) for i in lexical],
                added=[c["id"] for c in primary if c not in before],
                adjacent=[c["id"] for c in supplemental],
                concepts=[self.concepts.nodes[key]["name"] for key in self.concepts.match(question)]
                if self.concepts else [],
            )
        return primary, supplemental
