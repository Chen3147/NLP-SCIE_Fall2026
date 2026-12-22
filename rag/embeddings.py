"""Ollama embedding API client for the course vector index.

The course documents are small, so vectors are kept in this process. The
embedding model is a separate local dependency; when it is absent the caller
falls back to the sparse TF-IDF index and the offline mode stays dependency-free.
"""

import json
import math
import os
import threading
from urllib.error import URLError
from urllib.request import Request, urlopen

BASE = "http://127.0.0.1:11434"
EMBED_MODEL = os.environ.get("CAMPUS_EMBED_MODEL", "bge-m3")
_cache = {}
_lock = threading.Lock()


def available(model=None, timeout=2):
    model = model or EMBED_MODEL
    try:
        with urlopen(BASE + "/api/tags", timeout=timeout) as response:
            names = {item["name"] for item in json.load(response)["models"]}
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return model in names or model + ":latest" in names


def _embed_batch(texts, model, timeout):
    request = Request(
        BASE + "/api/embed",
        data=json.dumps({"model": model, "input": list(texts)}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=timeout) as response:
        data = json.load(response)
    vectors = data.get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise ValueError("embedding response does not match input")
    return vectors


def embed_texts(texts, model=None, timeout=120):
    """Return one vector per text. Identical chunks are cached for this process."""
    model = model or EMBED_MODEL
    texts = list(texts)
    missing = []
    with _lock:
        for text in texts:
            key = (model, text)
            if key not in _cache and text not in missing:
                missing.append(text)
    for start in range(0, len(missing), 32):
        batch = missing[start:start + 32]
        vectors = _embed_batch(batch, model, timeout)
        with _lock:
            for text, vector in zip(batch, vectors):
                _cache[(model, text)] = vector
    with _lock:
        return [_cache[(model, text)] for text in texts]


def normalize(vector):
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b))
