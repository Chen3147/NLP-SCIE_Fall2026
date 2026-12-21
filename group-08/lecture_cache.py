"""按 PDF 缓存原文和向量。各问答程序共用同一份本地缓存。"""
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile

import numpy as np

MODEL = "BAAI/bge-small-zh-v1.5"
SIZE = 600


def pdf_files(folder):
    files = sorted(folder.glob("*.pdf"))
    if not files:
        raise SystemExit(f"没有找到课件，请检查 {folder}")
    return files


def stamp(pdf):
    stat = pdf.stat()
    return [pdf.name, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino]


def signature(folder, size=SIZE, model=MODEL):
    info = [1, model, size, [stamp(pdf) for pdf in pdf_files(folder)]]
    return json.dumps(info, ensure_ascii=False).encode()


def read_pdf(pdf, size):
    import pymupdf

    chunks = []
    with pymupdf.open(pdf) as doc:
        for page, item in enumerate(doc, 1):
            text = item.get_text("text", sort=True).strip()
            for offset in range(0, len(text), size):
                part = text[offset:offset + size].strip()
                if part:
                    chunks.append(dict(source=pdf.name, page=page, text=part))
    return chunks


def load_course(folder, size=SIZE, model=MODEL):
    import faiss
    from sentence_transformers import SentenceTransformer

    folder = Path(folder)
    files = pdf_files(folder)
    before = signature(folder, size, model)
    cache = folder / ".course_cache"
    cache.mkdir(exist_ok=True)
    print("正在加载问题向量模型……", flush=True)
    encoder = SentenceTransformer(model, device="cpu")
    dim = encoder.get_embedding_dimension()
    index = faiss.IndexFlatIP(dim)
    chunks = []
    reused = 0
    for pdf in files:
        version = stamp(pdf)
        key = json.dumps([1, model, size, version]).encode()
        path = cache / (hashlib.sha256(key).hexdigest() + ".npz")
        try:
            with np.load(path, allow_pickle=False) as saved:
                rows = json.loads(saved["rows"].item())
                vectors = saved["vectors"]
            if vectors.shape != (len(rows), dim) or vectors.dtype != np.float32:
                raise ValueError("向量格式不匹配")
            reused += 1
        except (OSError, ValueError, EOFError, BadZipFile, KeyError):
            print(f"建立缓存：{pdf.name}", flush=True)
            rows = read_pdf(pdf, size)
            vectors = np.empty((0, dim), dtype=np.float32)
            if rows:
                vectors = encoder.encode([r["text"] for r in rows], normalize_embeddings=True)
                vectors = np.asarray(vectors, dtype=np.float32)
            if stamp(pdf) != version:
                raise SystemExit("建库时课件有变动，请重新运行。")
            with NamedTemporaryFile(dir=cache, delete=False) as tmp:
                temp = Path(tmp.name)
                try:
                    np.savez(tmp, rows=json.dumps(rows, ensure_ascii=False), vectors=vectors)
                    tmp.close()
                    temp.replace(path)
                finally:
                    tmp.close()
                    temp.unlink(missing_ok=True)
        if rows:
            index.add(vectors)
            chunks.extend(rows)
        else:
            print(f"{pdf.name} 未提取到文字，请检查是否为扫描件。")
    if before != signature(folder, size, model):
        raise SystemExit("加载期间课件发生变化，请重新运行。")
    if not chunks:
        raise SystemExit("没有读到课件文字。")
    print(f"共 {len(files)} 份课件，{len(chunks)} 段；复用 {reused} 份，新建 {len(files)-reused} 份。")
    return chunks, encoder, index

