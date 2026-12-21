"""Check exported paper figures and source statistics entirely offline."""
from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

import pymupdf
from PIL import Image

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent


def csv_rows(name):
    with (BASE/'source_data'/name).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def audit():
    manifest = json.loads((BASE/'source_data/figure_manifest.json').read_text())
    for item in manifest['inputs']:
        digest = hashlib.sha256((ROOT/item['path']).read_bytes()).hexdigest()
        assert digest == item['sha256'], f"Changed source: {item['path']}"
    assert manifest['new_paid_api_requests'] == 0
    assert len(manifest['figures']) == 5
    exports = []
    for filename in manifest['figures']:
        stem = Path(filename).stem
        with Image.open(BASE/'figures'/filename) as image:
            dpi = image.info['dpi']
            assert all(abs(v-600) < .1 for v in dpi)
            assert image.width == 4320
            pixels = image.size
        with pymupdf.open(BASE/'figures'/f'{stem}.pdf') as doc:
            assert len(doc) == 1
            page = doc[0]
            width = page.rect.width*25.4/72
            height = page.rect.height*25.4/72
            assert abs(width-182.88) < .01 and height < 170
            assert page.get_text().strip(), f'{stem}: missing selectable text'
            fonts = page.get_fonts()
            assert fonts
            for font in fonts:
                _, extension, _, content = doc.extract_font(font[0])
                assert extension == 'ttf' and content, f'{stem}: font not embedded as TrueType'
        svg = ET.parse(BASE/'figures'/f'{stem}.svg')
        text_count = len(svg.findall('.//{http://www.w3.org/2000/svg}text'))
        assert text_count > 0, f'{stem}: missing editable SVG text'
        exports.append({'figure': stem, 'width_mm': round(width, 2),
            'height_mm': round(height, 2), 'png_pixels': pixels,
            'png_dpi': [round(v, 2) for v in dpi],
            'pdf_true_type_fonts_embedded': True, 'svg_text_nodes': text_count})
    with pymupdf.open(BASE/'figures/report_figures.pdf') as doc:
        assert len(doc) == 5

    # Recalculate binary outcomes directly from the committed question records.
    rows = [json.loads(line) for line in (ROOT/'benchmarks/full/results.jsonl').read_text().splitlines()]
    for row in csv_rows('fig02_quality.csv'):
        size = int(row['chunk_size']); metric = row['metric']
        selected = [r for r in rows if r['size'] == size and r['split'] == 'test'
                    and r['answerable'] == (metric != 'refusal')]
        successes = sum(r['recall_at_5'] == 1 if metric == 'evidence' else
                        r['grade']['correct'] if metric == 'correct' else
                        r['result']['status'] == 'refused' for r in selected)
        assert int(row['successes']) == successes and int(row['n']) == len(selected)
        estimate = float(row['estimate'])
        assert math.isclose(estimate, successes/len(selected))
        assert 0 <= float(row['wilson_lower']) <= estimate <= float(row['wilson_upper']) <= 1

    summary = json.loads((ROOT/'benchmarks/full/summary.json').read_text())
    for row in csv_rows('fig03_cost.csv'):
        run = next(r for r in summary['runs'] if r['config']['size'] == int(row['chunk_size']))
        for kind in ('generation_tokens', 'grading_tokens', 'total_tokens'):
            assert int(row[kind]) == sum(run[s][kind] for s in ('dev', 'test'))
    assert sum(int(r['total_tokens']) for r in csv_rows('fig03_cost.csv')) == summary['total_tokens']
    for row in csv_rows('fig03_latency.csv'):
        assert int(row['n_requests_with_latency']) == sum(
            r['size'] == int(row['chunk_size']) and r['split'] == 'test'
            and r['result']['request_attempts'] > 0 for r in rows)

    return {'status': 'passed', 'new_api_requests': 0, 'combined_pdf_pages': 5,
        'input_hashes_verified': len(manifest['inputs']),
        'source_statistics_verified': ['test outcome counts and intervals', 'generation and grading costs', 'latency populations'],
        'exports': exports,
        'visual_qa': {'method': 'Python previews of all five exports',
                      'checked': ['panel labels', 'legends', 'numbers', 'font rendering', 'source crop'],
                      'status': 'manually reviewed; automated bounds check also performed by plot_results.py'},
        'scope': 'generic paper-style course-report figures; v2 performance not measured'}


if __name__ == '__main__':
    result = audit()
    (BASE/'source_data/figure_audit.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps({'status': result['status'], 'figures': len(result['exports']),
                      'combined_pdf_pages': 5, 'new_api_requests': 0}))
