"""Small development-set benchmark. No paid calls unless --live-limit is set."""
import argparse
import hashlib
import json
import os
import statistics
import time

import rag
from evaluate import evidence_recall


def bounded_hits(hits, max_chars=1200):
    """Bound input context as well as output tokens for the paid smoke check."""
    result = []
    candidates = hits[:5]
    per_hit = max_chars // max(1, len(candidates))
    for hit in candidates:
        text = hit['text'][:per_hit]
        result.append(dict(hit, text=text))
    return result


def run(label, size=384, live_limit=0, max_output_tokens=384, threshold=.55):
    if not 0 <= live_limit <= 3:
        raise ValueError('live-limit 必须在 0 到 3 之间')
    if not 128 <= max_output_tokens <= 512:
        raise ValueError('输出上限必须在 128 到 512 之间')
    if not label or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in label):
        raise ValueError('label 只能包含字母、数字、下划线或连字符')
    if live_limit and not os.getenv('DEEPSEEK_API_KEY'):
        raise ValueError('在线冒烟测试需要 DEEPSEEK_API_KEY')
    dataset = rag.ROOT / 'evaluation.jsonl'
    rows = [json.loads(s) for s in dataset.read_text(encoding='utf-8').splitlines() if s.strip()]
    rows = [r for r in rows if r['split'] == 'dev']
    old_index, old_request = rag.INDEX, rag.json_request
    rag.INDEX = rag.ROOT / f'data/benchmark_index_{size}'
    calls, live, retrieved = [], [], []
    try:
        start = time.perf_counter()
        rebuilt = not (rag.INDEX / 'metadata.json').exists()
        if rebuilt:
            rag.build(size, 32)
        engine = rag.Retriever()
        setup_ms = round((time.perf_counter() - start) * 1000, 2)
        for row in rows:
            start = time.perf_counter()
            hits = engine.search(row['question'], 5)
            selector = getattr(rag, 'select_evidence', lambda hs, t: [h for h in hs if h['score'] >= t])
            retrieved.append(dict(id=row['id'], answerable=row['answerable'],
                                  recall_at_5=evidence_recall(hits, row['evidence']),
                                  context_recall=evidence_recall(selector(hits, threshold), row['evidence']),
                                  latency_ms=round((time.perf_counter() - start) * 1000, 2),
                                  hit_ids=[h['id'] for h in hits],
                                  scores=[h['score'] for h in hits]))

        def limited_request(messages, **kwargs):
            # Count attempts, including malformed output; never let repair/retry
            # logic silently expand the configured paid request budget.
            if len(calls) >= live_limit:
                raise RuntimeError('benchmark request budget exhausted')
            from openai import OpenAI
            call = {'usage': {}, 'status': 'error'}
            calls.append(call)
            with OpenAI(api_key=os.environ['DEEPSEEK_API_KEY'],
                        base_url=os.getenv('DEEPSEEK_BASE_URL', 'https://api.deepseek.com'),
                        max_retries=0, timeout=30) as client:
                response = client.chat.completions.create(
                    model=os.getenv('DEEPSEEK_MODEL', 'deepseek-flash'),
                    messages=messages, temperature=0, max_tokens=max_output_tokens,
                    response_format={'type': 'json_object'},
                    extra_body={'thinking': {'type': 'disabled'}})
            call['usage'] = response.usage.model_dump() if response.usage else {}
            call['finish_reason'] = response.choices[0].finish_reason
            if call['finish_reason'] == 'length':
                raise ValueError('输出达到上限')
            data = json.loads(response.choices[0].message.content or '')
            call['status'] = 'completed'
            return data, call['usage']

        rag.json_request = limited_request
        # Revisit the development-set failure diagnosed in the original report.
        # The independent test split is not used to tune this refactor.
        positive = next(r for r in rows if r['id'] == 'q09')
        negative = next(r for r in rows if not r['answerable'])
        samples = [positive, negative] + [r for r in rows if r['id'] not in (positive['id'], negative['id'])]
        for row in samples[:live_limit]:
            if len(calls) >= live_limit:
                break
            hits = bounded_hits(engine.search(row['question'], 5))
            result = rag.answer(row['question'], hits, threshold=threshold)
            live.append(dict(id=row['id'], question=row['question'],
                             expected_status='answered' if row['answerable'] else 'refused',
                             result=result))
            if result['status'] == 'error':
                break
        recalls = [r['recall_at_5'] for r in retrieved if r['answerable']]
        summary = {
            'label': label, 'dataset_split': 'dev',
            'dataset_sha256': hashlib.sha256(dataset.read_bytes()).hexdigest(),
            'corpus': engine.meta['fingerprint'], 'embedding': engine.meta['model'],
            'generation_model': os.getenv('DEEPSEEK_MODEL', 'deepseek-flash'),
            'pipeline': getattr(rag, 'PIPELINE_VERSION', 'legacy-per-chunk-threshold'),
            'prompt_version': rag.PROMPT_VERSION,
            'rag_entrypoint_sha256': hashlib.sha256(rag.ROOT.joinpath('rag.py').read_bytes()).hexdigest(),
            'size': size, 'overlap': 32, 'top_k': 5,
            'threshold': threshold, 'threshold_source': 'original_REPORT.html_384_config',
            'pages': sum(r['pages'] for r in engine.meta['report']),
            'chunks': len(engine.meta['chunks']), 'rebuilt_index': rebuilt,
            'setup_ms': setup_ms, 'retrieval_count': len(retrieved),
            'answerable_count': len(recalls), 'region_recall_at_5': statistics.mean(recalls),
            'context_region_recall': statistics.mean(r['context_recall'] for r in retrieved if r['answerable']),
            'mean_search_ms': statistics.mean(r['latency_ms'] for r in retrieved),
            'live_request_limit': live_limit, 'live_request_count': len(calls),
            'max_output_tokens_per_request': max_output_tokens,
            'max_live_context_chars': 1200, 'live_calls': calls,
            'live_total_tokens': sum(c['usage'].get('total_tokens', 0) for c in calls),
            'live_results': live, 'retrieval_results': retrieved,
        }
        path = rag.ROOT / f'data/benchmarks/{label}.json'
        rag.dump(path, summary)
        print(json.dumps({k: v for k, v in summary.items()
                          if k not in ('corpus', 'retrieval_results', 'live_calls', 'live_results')},
                         ensure_ascii=False, indent=2))
        print('Saved:', path)
        return summary
    finally:
        rag.INDEX, rag.json_request = old_index, old_request


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--label', default='local')
    parser.add_argument('--size', type=int, choices=(128, 384), default=384)
    parser.add_argument('--live-limit', type=int, default=0)
    parser.add_argument('--max-output-tokens', type=int, default=384)
    parser.add_argument('--threshold', type=float, default=.55)
    args = parser.parse_args()
    run(args.label, args.size, args.live_limit, args.max_output_tokens, args.threshold)
