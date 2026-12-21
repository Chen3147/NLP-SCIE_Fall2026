import os

from sources import ARTIFACTS

MODEL = "BAAI/bge-small-zh-v1.5"
REVISION = "7999e1d3359715c523056ef9478215996d62a620"
DIMENSION = 512
MAX_TOKENS = 512
CACHE = ARTIFACTS / "hf" / "hub"

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


def load_model(allow_download=False):
    from sentence_transformers import SentenceTransformer

    snapshot = CACHE / "models--BAAI--bge-small-zh-v1.5" / "snapshots" / REVISION
    if snapshot.is_dir() and (snapshot / "model.safetensors").is_file():
        return SentenceTransformer(str(snapshot), device="cpu", local_files_only=True)
    if not allow_download:
        raise FileNotFoundError("未找到本地 BGE 模型，请先运行 ingest.py。")
    return SentenceTransformer(MODEL, revision=REVISION, cache_folder=str(CACHE), device="cpu")
