"""Lazy local embeddings; changing the model or device invalidates the cache."""
import os
from functools import lru_cache

from .config import project_path


def model_name():
    return os.getenv('EMBEDDING_MODEL_PATH') or os.getenv('EMBEDDING_MODEL', 'BAAI/bge-small-zh-v1.5')


@lru_cache(maxsize=1)
def _load_model(name, device):
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(name, device=device)


def load_model():
    name = model_name()
    if os.getenv('EMBEDDING_MODEL_PATH'):
        name = str(project_path(name))
    return _load_model(name, os.getenv('EMBEDDING_DEVICE', 'cpu'))
