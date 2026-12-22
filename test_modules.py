"""Regression checks for module boundaries, cost controls and evidence gating."""
import json
import sys
from types import SimpleNamespace

import pytest
from dotenv import dotenv_values

import rag
from benchmark import bounded_hits
from course_rag import config, embeddings, generation, retrieval


def test_demo_defaults_reject_weather_and_keep_the_definition():
    env = dotenv_values(config.ROOT / '.env.example')
    assert not env['DEEPSEEK_API_KEY']
    assert (env['CHUNK_SIZE'], env['CHUNK_OVERLAP'], env['TOP_K']) == ('384', '32', '5')
    threshold = float(env['MIN_SIMILARITY'])
    assert threshold == .55
    assert not rag.select_evidence([{'score': .332}], threshold)
    hits = [{'score': .560}, {'score': .551}, {'score': .549}]
    assert rag.select_evidence(hits, threshold) == hits


@pytest.mark.parametrize('missing', ['metadata.json', 'vectors.faiss', None])
def test_first_launch_only_builds_missing_index(tmp_path, monkeypatch, missing):
    monkeypatch.setattr(rag, 'INDEX', tmp_path)
    for name in ('metadata.json', 'vectors.faiss'):
        if name != missing:
            (tmp_path / name).touch()
    calls = []
    monkeypatch.setattr(rag, 'build', lambda: calls.append(True) or 387)
    assert rag.ensure_index() == (387 if missing else None)
    assert len(calls) == int(missing is not None)


def test_paths_are_relative_to_project():
    assert config.project_path('resource') == config.ROOT / 'resource'
    assert config.project_path('/tmp/example') == config.project_path('/tmp/example').absolute()


def test_embedding_cache_tracks_model_and_device(monkeypatch):
    loads = []
    def fake_model(name, device):
        loads.append((name, device))
        return object()
    monkeypatch.setitem(sys.modules, 'sentence_transformers', SimpleNamespace(SentenceTransformer=fake_model))
    monkeypatch.delenv('EMBEDDING_MODEL_PATH', raising=False)
    monkeypatch.setenv('EMBEDDING_MODEL', 'model-a')
    monkeypatch.setenv('EMBEDDING_DEVICE', 'cpu')
    embeddings._load_model.cache_clear()
    try:
        assert embeddings.load_model() is embeddings.load_model()
        monkeypatch.setenv('EMBEDDING_MODEL', 'model-b')
        embeddings.load_model()
        monkeypatch.setenv('EMBEDDING_DEVICE', 'mps')
        embeddings.load_model()
        assert loads == [('model-a', 'cpu'), ('model-b', 'cpu'), ('model-b', 'mps')]
    finally:
        embeddings._load_model.cache_clear()


def test_query_threshold_keeps_lower_scoring_definitions():
    hits = [{'id': 'related', 'score': .8}, {'id': 'definition', 'score': .4}]
    assert generation.select_evidence(hits, .7) == hits
    assert generation.select_evidence(hits, .9) == []
    assert generation.select_evidence([], 0) == []


def test_below_threshold_never_calls_api(monkeypatch):
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'test-placeholder')
    result = generation.answer('问题', [{'score': .2}], .5,
                               request=lambda *a: pytest.fail('unexpected API call'))
    assert result['status'] == 'refused'
    assert result['request_attempts'] == 0


def test_billed_invalid_json_usage_is_preserved(monkeypatch):
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'test-placeholder')
    monkeypatch.setenv('ANSWER_REPAIR_ATTEMPTS', '1')
    calls = []
    def request(messages):
        calls.append(1)
        if len(calls) == 1:
            raise generation.JsonResponseError('bad JSON', {'total_tokens': 10})
        return {'status': 'refused', 'reason': '缺少条件'}, {'total_tokens': 20}
    result = generation.answer('问题', [{'id': 'a', 'text': '证据', 'score': 1}], 0, request=request)
    assert result['status'] == 'refused'
    assert result['usage']['total_tokens'] == 30
    assert result['request_attempts'] == 2


def test_repairs_can_be_disabled(monkeypatch):
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'test-placeholder')
    monkeypatch.setenv('ANSWER_REPAIR_ATTEMPTS', '0')
    def request(messages):
        raise generation.JsonResponseError('too long', {'total_tokens': 12})
    result = generation.answer('问题', [{'id': 'a', 'text': '证据', 'score': 1}], 0, request=request)
    assert result['status'] == 'error'
    assert result['usage']['total_tokens'] == 12
    assert result['request_attempts'] == 1


def test_request_caps_explicit_token_limit(monkeypatch):
    captured = {}
    usage = {'total_tokens': 7}
    response = SimpleNamespace(usage=SimpleNamespace(model_dump=lambda: usage),
                               choices=[SimpleNamespace(finish_reason='length', message=SimpleNamespace(content='{}'))])
    class Client:
        def __init__(self, **kwargs):
            captured['client'] = kwargs
            self.chat = SimpleNamespace(completions=self)
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def create(self, **kwargs):
            captured['request'] = kwargs
            return response
    monkeypatch.setitem(sys.modules, 'openai', SimpleNamespace(OpenAI=Client))
    monkeypatch.setenv('MAX_OUTPUT_TOKENS', '128')
    monkeypatch.setenv('MAX_RETRIES', '0')
    with pytest.raises(generation.JsonResponseError) as error:
        generation.json_request([], max_tokens=600)
    assert captured['request']['max_tokens'] == 128
    assert captured['client']['max_retries'] == 0
    assert error.value.usage == usage


def test_long_question_is_rejected_before_api(monkeypatch):
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'test-placeholder')
    result = generation.answer('字' * 4001, [], request=lambda *a: pytest.fail('unexpected API call'))
    assert result['error'] == 'invalid_input'
    assert result['request_attempts'] == 0


@pytest.mark.parametrize('vector_count,dimension', [(2, 3), (1, 4)])
def test_inconsistent_index_requires_rebuild(tmp_path, monkeypatch, vector_count, dimension):
    meta = {'model': 'fake', 'fingerprint': {}, 'chunks': [{'id': 'a'}]}
    (tmp_path / 'metadata.json').write_text(json.dumps(meta))
    monkeypatch.setattr(retrieval, 'fingerprint', lambda resource: {})
    monkeypatch.setattr(retrieval, 'model_name', lambda: 'fake')
    monkeypatch.setattr(retrieval, 'load_model', lambda: SimpleNamespace(get_embedding_dimension=lambda: 3))
    monkeypatch.setitem(sys.modules, 'faiss', SimpleNamespace(
        read_index=lambda path: SimpleNamespace(ntotal=vector_count, d=dimension)))
    with pytest.raises(ValueError, match='重建索引'):
        retrieval.Retriever(tmp_path, tmp_path)


def test_live_context_is_bounded_without_mutation():
    hits = [{'id': str(i), 'text': '字' * 800} for i in range(3)]
    result = bounded_hits(hits)
    assert sum(len(h['text']) for h in result) == 1200
    assert len(result) == 3
    assert len(hits[1]['text']) == 800


def test_citation_parser_does_not_mutate_model_reply():
    reply = {'status': 'answered', 'claims': [{'text': '结论', 'citation_ids': ['a', 'a']}]}
    result = generation.parse_answer(reply, [{'id': 'a', 'sources': []}])
    assert result['claims'][0]['citation_ids'] == ['a']
    assert reply['claims'][0]['citation_ids'] == ['a', 'a']


def test_chunk_deduplication_keeps_sources_and_code_indentation():
    from course_rag.documents import deduplicate_chunks
    one = {'file': 'a.pdf', 'page': 1, 'region': 1}
    two = dict(one, page=2)
    items = [{'id': 'a', 'text': '  x = 1', 'sources': [one]},
             {'id': 'b', 'text': '  x = 1', 'sources': [one, two]},
             {'id': 'c', 'text': 'x = 1', 'sources': [two]}]
    result = deduplicate_chunks(items)
    assert len(result) == 2
    assert result[0]['sources'] == [one, two]
    assert items[0]['sources'] == [one]


@pytest.mark.parametrize('changed', ['size', 'overlap', 'embedding', 'top_k', 'pipeline', 'chunk_policy', 'corpus'])
def test_stale_calibration_is_not_applied(tmp_path, changed):
    meta = {'size': 384, 'overlap': 32, 'model': 'bge', 'fingerprint': {}, 'chunk_policy': 'exact-text-dedup-v1'}
    cal = {'size': 384, 'overlap': 32, 'embedding': 'bge', 'corpus': {},
           'chunk_policy': 'exact-text-dedup-v1', 'pipeline': rag.PIPELINE_VERSION,
           'top_k': 5, 'threshold': .55}
    path = tmp_path / 'calibration.json'
    path.write_text(json.dumps(cal))
    assert rag.calibrated_threshold(meta, 5, path) == .55
    cal[changed] = 'different'
    path.write_text(json.dumps(cal))
    assert rag.calibrated_threshold(meta, 5, path) is None


def test_grading_retry_reuses_answer_and_preserves_paid_usage(tmp_path, monkeypatch):
    import evaluate
    row = {'id': 'a', 'question': '问题', 'evidence': [], 'answerable': True, 'split': 'dev'}
    path = tmp_path / 'a.json'
    cached = dict(row, result={'status': 'answered', 'answer': '答案', 'usage': {'total_tokens': 12}},
                  grade={'method': 'grading_error', 'usage': {'total_tokens': 5}, 'request_attempts': 1})
    path.write_text(json.dumps(cached))
    monkeypatch.setattr(rag, 'answer', lambda *a: pytest.fail('answer regenerated unnecessarily'))
    monkeypatch.setattr(evaluate, 'grade', lambda *a: {'method': 'same_model_assisted_not_human',
        'correct': True, 'usage': {'total_tokens': 7}, 'request_attempts': 1})
    result = evaluate.evaluate_one(row, [], .55, path)
    assert result['result']['usage']['total_tokens'] == 12
    assert result['grade']['usage']['total_tokens'] == 12
    assert result['grade']['request_attempts'] == 2
    monkeypatch.setattr(evaluate, 'grade', lambda *a: pytest.fail('successful grade repeated'))
    assert evaluate.evaluate_one(row, [], .55, path) == result


def test_failed_grader_keeps_billed_usage(monkeypatch):
    import evaluate
    row = {'answerable': True, 'question': '问题', 'reference_answer': '参考', 'evidence': []}
    def request(*args, **kwargs):
        raise generation.JsonResponseError('truncated', {'total_tokens': 15})
    monkeypatch.setattr(rag, 'json_request', request)
    result = evaluate.grade(row, {'status': 'answered', 'claims': [], 'sources': []})
    assert result['method'] == 'grading_error'
    assert result['usage']['total_tokens'] == 15


def test_full_summary_includes_grader_cost():
    from evaluate import summarize
    row = {'split': 'test', 'answerable': True, 'hits': [], 'threshold': .55, 'recall_at_5': 0,
           'result': {'status': 'refused', 'usage': {'total_tokens': 10}, 'latency_ms': 1, 'request_attempts': 1},
           'grade': {'method': 'status_rule', 'correct': False, 'usage': {'total_tokens': 7}, 'request_attempts': 1}}
    summary = summarize([row], 'test')
    assert summary['total_tokens'] == 17
    assert summary['grading_tokens'] == 7
    assert summary['api_requests'] == 2


def test_generation_retry_counts_failed_request_cost(tmp_path, monkeypatch):
    import evaluate
    row = {'id': 'a', 'question': '问题', 'evidence': [], 'answerable': True, 'split': 'dev'}
    path = tmp_path / 'a.json'
    path.write_text(json.dumps(dict(row,
        result={'status': 'error', 'error': 'ValueError', 'usage': {'total_tokens': 11}, 'request_attempts': 1},
        grade={'method': 'service_error'})))
    monkeypatch.setattr(rag, 'answer', lambda *a: {'status': 'answered', 'usage': {'total_tokens': 13}, 'request_attempts': 1})
    monkeypatch.setattr(evaluate, 'grade', lambda *a: {'method': 'same_model_assisted_not_human', 'usage': {'total_tokens': 5}, 'request_attempts': 1})
    result = evaluate.evaluate_one(row, [], .55, path)
    assert result['result']['usage']['total_tokens'] == 24
    assert result['result']['request_attempts'] == 2
    assert result['previous_failures'][0]['generation_error'] == 'ValueError'
