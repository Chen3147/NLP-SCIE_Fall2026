"""Bounded PDF-region image evidence for layout-dependent course questions."""
import base64
import hashlib
import json
import os
import re
from functools import lru_cache
from pathlib import Path
from threading import RLock

_PDF_LOCK = RLock()  # PyMuPDF operations must not overlap in evaluator threads.

VISUAL_PROMPT = '''evidence 的原图与文字具有相同证据 ID。原图中可能有文字抽取遗漏的竖式、表格、上下标、填空答案和图示。
根据位置、对齐、横线、列标题及答案标注读取：区分运算中的中间值和最终答案，保留前导零。题干与印出的解答要分别理解。
只读出清楚可辨的内容；看不清时说明具体缺失，不编造。不得把检索到的示例图当作用户未提供的具体题目。仍须逐段引用有效 evidence ID。'''
AUTO_QUESTION = re.compile(r'竖式|算式|图中|图示|图上|原图|图表|表格|填空|平方取中|折叠法|移位叠加|间界叠加|\d{3,}')
MISSING_QUESTION = re.compile(r'没有(?:给|提供|上传)|未(?:给|提供|上传)|缺少(?:具体|题目|条件)')


def vision_config(mode=None):
    mode = mode or os.getenv('VISION_MODE', 'auto')
    count = int(os.getenv('VISION_MAX_REGIONS', '2'))
    side = int(os.getenv('VISION_MAX_SIDE', '1200'))
    if mode not in ('auto', 'always', 'off'):
        raise ValueError('VISION_MODE 必须为 auto、always 或 off')
    if not 1 <= count <= 3 or not 640 <= side <= 1600:
        raise ValueError('图像分区上限必须为 1–3，最长边必须为 640–1600')
    return {'mode': mode, 'max_regions': count, 'max_side': side}


def wants_images(question, mode):
    return mode == 'always' or (mode == 'auto' and not MISSING_QUESTION.search(question)
                                and bool(AUTO_QUESTION.search(question)))


def source_path(resource, source):
    root = Path(resource).resolve()
    path = (root / source['file']).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() != '.pdf':
        raise ValueError('图像证据必须来自课程资料目录内的 PDF')
    return path


@lru_cache(maxsize=24)
def _render_region(path, page_number, bbox, side, file_size, modified_ns):
    # File metadata is part of the cache key so changed PDFs are re-rendered.
    import pymupdf as fitz
    with _PDF_LOCK, fitz.open(path) as doc:
        if not 1 <= page_number <= len(doc):
            raise ValueError('原图页码超出范围')
        page = doc[page_number - 1]
        clip = fitz.Rect(bbox)
        if clip.is_empty or clip.is_infinite or not page.rect.contains(clip):
            raise ValueError('原图分区边界无效')
        scale = side / max(clip.width, clip.height)
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip,
                              colorspace=fitz.csRGB, alpha=False)
        png = pix.tobytes('png')
        return png, pix.width, pix.height


def region_image(resource, source, side=1200):
    path = source_path(resource, source)
    stat = path.stat()
    return _render_region(str(path), source['page'], tuple(source['bbox']), side,
                          stat.st_size, stat.st_mtime_ns)


def _has_embedded_image(resource, source):
    import pymupdf as fitz
    path = source_path(resource, source)
    with _PDF_LOCK, fitz.open(path) as doc:
        page = doc[source['page'] - 1]
        clip = fitz.Rect(source['bbox'])
        return any(info['width'] >= 80 and info['height'] >= 60
                   and (fitz.Rect(info['bbox']) & clip).get_area() >= clip.get_area() * .01
                   for info in page.get_image_info())


def image_parts(hits, resource, settings, evidence_ids=None):
    """Attach unique physical regions and identify each image by evidence ID."""
    candidates, seen = [], set()
    for hit in hits:
        if evidence_ids is not None and hit['id'] not in evidence_ids:
            continue
        if not hit.get('sources'):
            continue
        source = hit['sources'][0]
        key = (source['file'], source['page'], tuple(source['bbox']))
        if key in seen:
            continue
        seen.add(key)
        candidates.append((hit, source))
    if evidence_ids is None:
        # Prefer embedded-image regions: these are the ones native PDF text
        # extraction cannot read. Stable sorting preserves retrieval order.
        candidates.sort(key=lambda pair: not _has_embedded_image(resource, pair[1]))
    parts, images = [], []
    limit = settings['max_regions']
    if evidence_ids is None and settings['mode'] == 'auto':
        limit = 1  # Focus on the strongest region; avoid unrelated extra diagrams.
    for hit, source in candidates[:limit]:
        png, width, height = region_image(resource, source, settings['max_side'])
        parts.extend([{'type': 'text', 'text': f"原图对应 evidence ID：{hit['id']}"},
                      {'type': 'image_url', 'image_url': {
                          'url': 'data:image/png;base64,' + base64.b64encode(png).decode('ascii'),
                          'detail': 'high'}}])
        images.append({'evidence_id': hit['id'], 'source': source,
                       'sha256': hashlib.sha256(png).hexdigest(),
                       'width': width, 'height': height})
    return parts, images


def prepare_evidence(question, hits, resource, mode=None):
    settings = vision_config(mode)
    info = dict(settings, image_count=0, images=[])
    text = json.dumps({'question': question,
                       'evidence': [{'id': h['id'], 'text': h['text']} for h in hits]}, ensure_ascii=False)
    if not wants_images(question, settings['mode']):
        return text, info
    model = os.getenv('DEEPSEEK_MODEL', 'deepseek-flash')
    if model not in ('deepseek-flash', 'deepseek-v4-flash', 'deepseek-v4-flash-vision-exp'):
        raise ValueError('当前模型未配置图像支持，请使用 deepseek-flash 或切换为仅文字')
    parts, images = image_parts(hits, resource, settings)
    if not images:
        raise ValueError('检索证据没有可读取的原图分区')
    info.update(image_count=len(images), images=images)
    return [{'type': 'text', 'text': text}] + parts, info
