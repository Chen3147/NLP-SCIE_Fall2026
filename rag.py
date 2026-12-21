"""Compatibility API and CLI for the modular course RAG components."""
import argparse
import json
import sys

from course_rag.config import ROOT, RESOURCE, INDEX, generation_config
from course_rag.documents import chunks, dump
from course_rag.embeddings import load_model, model_name
from course_rag.generation import PROMPT_VERSION, SYSTEM_PROMPT, parse_answer, select_evidence
from course_rag import documents, generation, retrieval, vision

PIPELINE_VERSION = 'query-gate-visual-v3'


def calibrated_threshold(meta, top_k, path):
    return retrieval.calibrated_threshold(meta, top_k, path, PIPELINE_VERSION)


def fingerprint():
    return documents.fingerprint(RESOURCE)


def extract():
    return documents.extract(RESOURCE, INDEX)


def build(size=None, overlap=None, *, index_dir=None):
    return retrieval.build(RESOURCE, INDEX if index_dir is None else index_dir, size, overlap)


class Retriever(retrieval.Retriever):
    def __init__(self, *, index_dir=None):
        super().__init__(RESOURCE, INDEX if index_dir is None else index_dir)


def json_request(messages, max_tokens=None):
    return generation.json_request(messages, max_tokens)


def answer(question, hits, threshold=None, *, visual_mode=None):
    # Preserve the public injection seam used by evaluators and smoke checks.
    return generation.answer(question, hits, threshold, request=json_request,
        evidence_provider=lambda question, evidence: vision.prepare_evidence(
            question, evidence, RESOURCE, visual_mode))


def ensure_index():
    """Build missing files on first launch without replacing an existing choice of size."""
    if not all((INDEX / name).is_file() for name in ('metadata.json', 'vectors.faiss')):
        return build()
    return None


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['extract','build','ensure','search'])
    parser.add_argument('--question', default='栈和队列有什么区别？')
    parser.add_argument('--size', type=int)
    args = parser.parse_args()
    if args.command == 'extract':
        records, report = extract(); print(json.dumps({'regions':len(records),'pages':sum(x['pages'] for x in report)},ensure_ascii=False))
    elif args.command == 'ensure':
        count = ensure_index()
        print('沿用已有索引' if count is None else f'索引已建立，共 {count} 个片段')
    elif args.command == 'build': print('片段数：', build(args.size))
    else: print(json.dumps(Retriever().search(args.question),ensure_ascii=False,indent=2))
