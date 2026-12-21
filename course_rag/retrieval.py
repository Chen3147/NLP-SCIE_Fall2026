"""Local vector index construction and retrieval."""
import json
import os

from .documents import chunks, deduplicate_chunks, dump, extract, fingerprint
from .embeddings import load_model, model_name


def build(resource, index_dir, size=None, overlap=None):
    import faiss
    size = int(os.getenv('CHUNK_SIZE', '384')) if size is None else size
    overlap = int(os.getenv('CHUNK_OVERLAP', '32')) if overlap is None else overlap
    if not 0 <= overlap < size <= 480:
        raise ValueError('要求 0 <= overlap < chunk_size <= 480')
    records, report = extract(resource, index_dir)
    model = load_model()
    raw_items = chunks(records, model.tokenizer, size, overlap)
    items = deduplicate_chunks(raw_items)
    vectors = model.encode([x['text'] for x in items], normalize_embeddings=True, show_progress_bar=True).astype('float32')
    index = faiss.IndexFlatIP(vectors.shape[1]); index.add(vectors)
    index_dir.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(index_dir / 'vectors.faiss'))
    dump(index_dir / 'metadata.json', {'model': model_name(), 'size': size, 'overlap': overlap, 'fingerprint': fingerprint(resource), 'chunks': items, 'report': report, 'chunk_policy': 'exact-text-dedup-v1', 'raw_chunk_count': len(raw_items)})
    return len(items)


class Retriever:
    def __init__(self, resource, index_dir):
        import faiss
        self.meta = json.loads((index_dir / 'metadata.json').read_text(encoding='utf-8'))
        if self.meta['fingerprint'] != fingerprint(resource) or self.meta['model'] != model_name():
            raise ValueError('资料或向量模型已变化，请重建索引')
        self.model = load_model()
        self.index = faiss.read_index(str(index_dir / 'vectors.faiss'))
        if self.index.ntotal != len(self.meta['chunks']):
            raise ValueError('索引与片段数量不一致，请重建索引')
        if self.index.d != self.model.get_embedding_dimension():
            raise ValueError('索引与模型向量维度不一致，请重建索引')
    def search(self, question, k=5):
        if not question.strip(): raise ValueError('请输入问题')
        if len(question)>4000: raise ValueError('问题不能超过 4000 字符')
        if not 1 <= k <= 20: raise ValueError('top-k 必须在 1 到 20 之间')
        vector = self.model.encode(['为这个句子生成表示以用于检索相关文章：'+question], normalize_embeddings=True).astype('float32')
        scores, ids = self.index.search(vector, min(k, self.index.ntotal))
        return [dict(self.meta['chunks'][i], score=float(score)) for i, score in zip(ids[0], scores[0]) if i >= 0]


def calibrated_threshold(meta, top_k, path, pipeline):
    """Use a threshold only for the exact retrieval configuration it evaluated."""
    import math
    try:
        calibration = json.loads(path.read_text(encoding='utf-8'))
        expected = {'size': meta['size'], 'overlap': meta['overlap'],
                    'corpus': meta['fingerprint'], 'embedding': meta['model'],
                    'chunk_policy': meta.get('chunk_policy', 'legacy'),
                    'top_k': top_k, 'pipeline': pipeline}
        if any(calibration.get(key) != value for key, value in expected.items()):
            return None
        value = calibration['threshold']
        return value if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1 else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
