import hashlib
import json

from sources import PROJECT

CORRECTIONS = PROJECT / "lecture_corrections.json"


def correction_revision():
    return hashlib.sha256(CORRECTIONS.read_bytes()).hexdigest()


def apply_corrections(chunks, tokenizer, max_tokens):
    by_id = {chunk["id"]: chunk for chunk in chunks}
    source = CORRECTIONS.read_bytes()
    data = json.loads(source)
    seen = set()
    for entry in data:
        chunk_id = entry["chunk"]
        chunk = by_id.get(chunk_id)
        if chunk is None or chunk_id in seen:
            raise ValueError(f"校订片段找不到或重复：{chunk_id}")
        seen.add(chunk_id)
        signature = hashlib.sha256(chunk["quote"].encode("utf-8")).hexdigest()
        if signature != entry["original_sha256"]:
            raise ValueError(f"校订所对应的原文已变更，请复核：{chunk_id}")
        revised = f'{chunk["section"]}\n{entry["text"]}'
        if len(tokenizer.encode(revised, verbose=False)) > max_tokens:
            raise ValueError(f"校订片段超过嵌入上限：{chunk_id}")
        chunk["text"] = revised
        chunk["correction"] = entry["review"]
    return hashlib.sha256(source).hexdigest()
