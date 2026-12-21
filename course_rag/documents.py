"""PDF extraction, provenance and tokenizer-aware chunking; no model calls."""
import hashlib
import json
import re


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def deduplicate_chunks(items):
    """Merge byte-identical chunk text while keeping every original source.

    Whitespace inside code is significant, so approximate text normalization is
    intentionally avoided here.
    """
    groups = {}
    for item in items:
        if item['text'] not in groups:
            groups[item['text']] = dict(item, sources=[])
        sources = groups[item['text']]['sources']
        for source in item['sources']:
            if source not in sources:
                sources.append(source)
    return list(groups.values())


def fingerprint(resource):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(resource.glob('*.pdf'))}


def extract(resource, index_dir):
    import pymupdf as fitz
    records, report, seen = [], [], {}
    for path in sorted(resource.glob('*.pdf')):
        with fitz.open(path) as doc:
            warnings = []
            for number, page in enumerate(doc, 1):
                # Existing portrait handouts contain 2 columns x 3 rows.
                six = page.rect.height > page.rect.width
                w, h = page.rect.width, page.rect.height
                boxes = [fitz.Rect(c*w/2, r*h/3, (c+1)*w/2, (r+1)*h/3) for r in range(3) for c in range(2)] if six else [page.rect]
                for region, box in enumerate(boxes, 1):
                    raw = page.get_text('text', clip=box, sort=True)
                    lines = [s.rstrip() for s in raw.splitlines() if s.strip()]
                    content = '\n'.join(lines)
                    if len(content) < 40: warnings.append({'page': number, 'region': region, 'reason': '文字较少，需核查图示或封面'})
                    if not content: continue
                    source = {'file': path.name, 'chapter': path.stem, 'page': number, 'region': region, 'bbox': list(box)}
                    key = hashlib.sha256(re.sub(r'\s+', '', content).encode()).hexdigest()
                    if key in seen:
                        seen[key]['sources'].append(source)
                    else:
                        item = {'id': key[:20], 'text': content, 'sources': [source]}
                        records.append(item); seen[key] = item
            report.append({'file': path.name, 'pages': len(doc), 'layout': '六宫格' if six else '单页', 'warnings': warnings})
    if not records: raise ValueError(f'未找到可提取资料：{resource}')
    dump(index_dir.parent / 'extraction.json', {'records': records, 'report': report})
    return records, report


def chunks(records, tokenizer, size, overlap):
    if not 0 <= overlap < size or size > 480: raise ValueError('要求 0 <= overlap < chunk_size <= 480')
    result = []
    for record in records:
        # Token offsets preserve original code, punctuation and line breaks.
        encoded = tokenizer(record['text'], add_special_tokens=False, return_offsets_mapping=True)
        offsets = encoded['offset_mapping']
        start = 0
        while start < len(offsets):
            end = min(start + size, len(offsets))
            if end < len(offsets):
                for cut in range(end, max(start + size//2, start+overlap+1), -1):
                    if record['text'][offsets[cut-1][1]-1:offsets[cut-1][1]] in '。；;\n': end = cut; break
            text = record['text'][offsets[start][0]:offsets[end-1][1]]
            result.append({'id': f"{record['id']}-{start}", 'text': text, 'sources': record['sources']})
            if end == len(offsets): break
            start = end-overlap
    return result
