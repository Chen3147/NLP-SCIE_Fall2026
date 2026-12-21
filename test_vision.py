"""Check actual image payloads, provenance, budgets and text-only boundaries."""
import json

import pymupdf as fitz
import pytest

import rag
from course_rag import generation, vision


@pytest.fixture
def pdf_evidence(tmp_path):
    path = tmp_path / 'sample.pdf'
    with fitz.open() as doc:
        page = doc.new_page(width=400, height=300)
        page.insert_text((20, 50), 'H(key)=0088')
        doc.save(path)
    hits = [{'id': str(i), 'text': 'example', 'score': 1,
             'sources': [{'file': path.name, 'page': 1, 'region': i + 1,
                          'bbox': [0, 0, 200, 150] if i < 2 else [200, 0, 400, 150]}]}
            for i in range(3)]
    return tmp_path, hits


def test_plain_or_disabled_mode_never_opens_pdf(monkeypatch):
    monkeypatch.setattr(vision, 'image_parts', lambda *a, **k: pytest.fail('image work for a plain question'))
    for question, mode in [('什么是稳定排序？', 'auto'), ('竖式答案', 'off')]:
        content, info = vision.prepare_evidence(question, [], '/missing', mode)
        assert isinstance(content, str)
        assert info['image_count'] == 0


def test_absent_user_diagram_does_not_trigger_automatic_images():
    assert not vision.wants_images('没有给出图，求这张图的最短路径。', 'auto')
    assert vision.wants_images('读取这个竖式的最终答案', 'auto')
    assert vision.wants_images('这个例题', 'always')


def test_image_payload_deduplicates_regions_and_binds_ids(pdf_evidence):
    root, hits = pdf_evidence
    content, info = vision.prepare_evidence('竖式答案', hits, root, 'always')
    assert info['image_count'] == 2
    assert [image['evidence_id'] for image in info['images']] == ['0', '2']
    urls = [part['image_url'] for part in content if part['type'] == 'image_url']
    assert len(urls) == 2 and all(u['url'].startswith('data:image/png;base64,') for u in urls)
    assert all(u['detail'] == 'high' for u in urls)
    assert 'data:image' not in json.dumps(info)


def test_automatic_images_are_limited_to_one_region(pdf_evidence):
    root, hits = pdf_evidence
    content, info = vision.prepare_evidence('竖式答案', hits, root, 'auto')
    assert info['image_count'] == 1


def test_rendering_is_confined_to_pdf_region(pdf_evidence):
    root, hits = pdf_evidence
    png, width, height = vision.region_image(root, hits[0]['sources'][0], 640)
    assert png.startswith(b'\x89PNG') and max(width, height) <= 642
    source = dict(hits[0]['sources'][0], bbox=[-1, -1, 900, 900])
    with pytest.raises(ValueError, match='边界'):
        vision.region_image(root, source)
    with pytest.raises(ValueError, match='课程资料目录'):
        vision.source_path(root, {'file': '../outside.pdf'})


def test_unsupported_model_fails_before_sending_images(pdf_evidence, monkeypatch):
    root, hits = pdf_evidence
    monkeypatch.setenv('DEEPSEEK_MODEL', 'deepseek-v4-pro')
    with pytest.raises(ValueError, match='图像支持'):
        vision.prepare_evidence('竖式答案', hits, root, 'always')


def test_grounded_answer_receives_image_blocks(pdf_evidence, monkeypatch):
    root, hits = pdf_evidence
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'test-placeholder')
    captured = []
    def request(messages):
        captured.extend(messages)
        return {'status': 'answered', 'claims': [{'text': '0088', 'citation_ids': ['0']}]}, {'total_tokens': 9}
    result = generation.answer('竖式答案', hits, 0, request=request,
        evidence_provider=lambda question, evidence: vision.prepare_evidence(question, evidence, root, 'auto'))
    assert result['status'] == 'answered' and result['vision']['image_count'] == 1
    assert any(p['type'] == 'image_url' for p in captured[1]['content'])
    assert result['sources'][0]['id'] == '0'
    assert result['usage']['total_tokens'] == 9


def test_image_error_is_not_disguised_as_missing_evidence(pdf_evidence, monkeypatch):
    root, hits = pdf_evidence
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'test-placeholder')
    def broken(*args): raise ValueError('bad crop')
    result = generation.answer('竖式', hits, 0, evidence_provider=broken,
                               request=lambda *a: pytest.fail('API called after image failure'))
    assert result['status'] == 'error' and result['error'] == 'vision_error'
    assert result['request_attempts'] == 0


def test_real_reported_example_has_answers_only_in_image():
    source = {'file': '第9章_查找.pdf', 'page': 10, 'region': 5}
    with fitz.open(rag.RESOURCE / source['file']) as doc:
        page = doc[9]
        w, h = page.rect.width, page.rect.height
        source['bbox'] = [0, 2 * h / 3, w / 2, h]
        native = page.get_text('text', clip=fitz.Rect(source['bbox']))
    assert '0442205864' in native
    assert '0088' not in native and '6092' not in native
    assert vision._has_embedded_image(rag.RESOURCE, source)
    png, width, height = vision.region_image(rag.RESOURCE, source)
    assert png.startswith(b'\x89PNG') and width > 1000


def test_grader_sees_same_cited_original_image(pdf_evidence, monkeypatch):
    import evaluate
    root, hits = pdf_evidence
    _, info = vision.prepare_evidence('竖式', hits, root, 'auto')
    monkeypatch.setattr(rag, 'RESOURCE', root)
    calls = []
    def request(messages, **kwargs):
        calls.append(messages)
        return {'correct': True, 'citation_supported': True}, {'total_tokens': 4}
    monkeypatch.setattr(rag, 'json_request', request)
    row = {'answerable': True, 'question': '竖式', 'reference_answer': '0088', 'evidence': []}
    result = {'status': 'answered', 'sources': [hits[0]], 'vision': info,
              'claims': [{'text': '0088', 'citation_ids': ['0']}]}
    grade = evaluate.grade(row, result)
    assert grade['citation_supported'] is True
    assert any(p['type'] == 'image_url' for p in calls[0][1]['content'])
