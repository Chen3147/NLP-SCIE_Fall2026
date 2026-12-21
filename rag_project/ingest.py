import argparse
import hashlib
import json
import re
import uuid

from embedding import DIMENSION, MAX_TOKENS, MODEL, REVISION, load_model
from lecture_corrections import apply_corrections
from sources import ARTIFACTS, CHAPTERS, LECTURES, normalized, pdf_pages

TARGET_CHARS = 500
MAX_CHARS = 650
OVERLAP = 80
HEADER = re.compile(r"^(?:[一二三四五六七八九十]+[、．.]|\d+(?:\.\d+)+\s+)\s*\S")
FOOTER = re.compile(r"^\s*(?:\d{4}[/.-]\d{1,2}[/.-]\d{1,2}\s+)?\d{1,3}\s*$")


def collect_lectures():
    chunks_by_page = []
    manifest = []
    for (source_id, path), chapter in zip(LECTURES.items(), CHAPTERS, strict=True):
        section = chapter
        for page, raw in enumerate(pdf_pages(path), 1):
            lines = [line for line in raw.strip("\n").splitlines() if not FOOTER.fullmatch(line)]
            nonempty = [line.strip() for line in lines if line.strip()]
            title = nonempty[0] if nonempty else ""
            if HEADER.match(title) or (chapter == "第六章" and 2 <= len(title) <= 26):
                section = title
            text = "\n".join(lines).strip()
            status = "skipped-cover" if page == 1 else "low-text" if len("".join(text.split())) < 45 else "ok"
            if not text:
                status = "empty"
            manifest.append(dict(source_id=source_id, filename=path.name, page=page, section=section, status=status))
            if status not in {"skipped-cover", "empty"}:
                chunks_by_page.append((source_id, page, chapter, section, text))
    return chunks_by_page, manifest


def units(text):
    # Keep display equations and closely following explanations in the same unit when possible.
    units = []
    for paragraph in re.split(r"\n\s*\n", text):
        for sentence in re.split(r"(?<=[。！？；])(?=\s*\S)", paragraph.strip()):
            sentence = sentence.strip()
            if sentence:
                units.append(sentence)
    return units


def clean(text):
    return "\n".join(re.sub(r"[ \t]+", " ", normalized(line)).strip() for line in text.splitlines()).strip()


def split_page(text, section, tokenizer):
    def fits(piece, limit=MAX_CHARS):
        return len(piece) <= limit and len(tokenizer.encode(section + "\n" + clean(piece), verbose=False)) <= MAX_TOKENS

    parts = []
    for unit in units(text):
        while not fits(unit):
            if not unit:
                raise ValueError("小节标题超过 tokenizer 上限")
            end = min(len(unit) - 1, MAX_CHARS)
            while end > 1 and not fits(unit[:end]):
                end //= 2
            cut = max(unit.rfind("\n", 0, end), unit.rfind("；", 0, end))
            end = cut + 1 if cut >= end // 2 else end
            parts.append(unit[:end].strip())
            unit = unit[end:].strip()
        if unit:
            parts.append(unit)

    current = []
    for part in parts:
        joined = "\n".join([*current, part])
        if current and not fits(joined, TARGET_CHARS):
            yield "\n".join(current)
            overlap = []
            for previous in reversed(current):
                if len("\n".join([previous, *overlap])) > OVERLAP:
                    break
                overlap.insert(0, previous)
            current = overlap if fits("\n".join([*overlap, part])) else []
        current.append(part)
    if current:
        yield "\n".join(current)


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def activate_generation(generation):
    pointer = ARTIFACTS / f"{uuid.uuid4().hex}.tmp"
    pointer.write_text(generation, encoding="ascii")
    pointer.replace(ARTIFACTS / "active")


def build(*, corrected=True, activate=True):
    pages, manifest = collect_lectures()
    model = load_model(allow_download=True)
    chunks = []
    for source_id, page, chapter, section, raw in pages:
        pieces = list(split_page(raw, section, model.tokenizer))
        for offset, quote in enumerate(pieces):
            chunks.append({
                "id": f"{source_id}:{page}:{offset + 1}", "source_id": source_id,
                "filename": LECTURES[source_id].name, "chapter": chapter, "section": section,
                "page": page, "part": offset, "page_parts": len(pieces),
                "quote": quote, "text": f"{section}\n{clean(quote)}",
            })
    if not chunks:
        raise ValueError("未提取到讲义片段")
    revision = apply_corrections(chunks, model.tokenizer, MAX_TOKENS) if corrected else None
    return save_index(chunks, model, activate, manifest, revision)


def save_index(chunks, model, activate, manifest, revision, *, sample=False):
    import faiss
    import numpy as np

    vectors = model.encode(
        [chunk["text"] for chunk in chunks], batch_size=16,
        normalize_embeddings=True, show_progress_bar=True, convert_to_numpy=True,
    ).astype("float32")
    if vectors.shape != (len(chunks), DIMENSION) or not np.isfinite(vectors).all():
        raise ValueError("嵌入向量尺寸或数值异常")
    faiss.omp_set_num_threads(1)
    index = faiss.IndexFlatIP(DIMENSION)
    index.add(vectors)
    generation = uuid.uuid4().hex
    directory = ARTIFACTS / generation
    directory.mkdir(parents=True)
    faiss.write_index(index, str(directory / "lectures.faiss"))
    metadata = {
        "generation": generation, "embedding_model": MODEL,
        "embedding_revision": REVISION, "dimension": DIMENSION,
        "sample": sample,
        "sources": {} if sample else {source: digest(path) for source, path in LECTURES.items()},
        "manifest": manifest, "chunks": chunks,
        "correction_revision": revision,
    }
    (directory / "lectures.json").write_text(
        json.dumps(metadata, ensure_ascii=False), encoding="utf-8"
    )
    if activate:
        activate_generation(generation)
    label = "示例概念笔记" if sample else f"已检查 {len(manifest)} 页讲义"
    print(f"{label}，建立 {len(chunks)} 个片段：{generation}")
    return generation


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="给六章光电材料讲义建立本地检索索引")
    parser.add_argument("--raw", action="store_true", help="使用未校订的文本建立对照索引")
    parser.add_argument("--no-activate", action="store_true", help="保留当前运行的索引")
    parser.add_argument("--sample", action="store_true", help="用概念笔记构建演示索引，无需原始 PDF")
    args = parser.parse_args()
    if args.sample:
        if args.raw:
            parser.error("--sample 和 --raw 不能同时使用")
        from sample import sample_chunks
        save_index(sample_chunks(), load_model(allow_download=True), not args.no_activate, [], None, sample=True)
    else:
        build(corrected=not args.raw, activate=not args.no_activate)
