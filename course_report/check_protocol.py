"""Validate the experiment design or a reviewed v2 dataset without API calls."""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent


def validate_plan(plan):
    assert plan['status'] == 'designed_not_run'
    assert sum(s['development'] for s in plan['strata']) == plan['development_n']
    assert sum(s['test'] for s in plan['strata']) == plan['test_n']
    assert plan['test_n'] * len(plan['main_methods']) == plan['cost_policy']['main_generation_request_upper_bound']
    assert all(m['status'] == 'not_run_on_v2' for m in plan['main_methods'])
    return {'status': 'design_valid_not_executed', 'development_n': plan['development_n'],
            'test_n': plan['test_n'], 'main_generation_request_cap': plan['cost_policy']['main_generation_request_upper_bound'],
            'new_api_requests': 0}


def validate_dataset(rows, plan):
    errors = []; ids=set(); groups=defaultdict(set); source_groups=defaultdict(set); counts=Counter(); questions=set()
    legacy={json.loads(s)['question'].strip() for s in (ROOT/'evaluation.jsonl').read_text(encoding='utf-8').splitlines() if s.strip()}
    diagnostic=json.loads((ROOT/'benchmarks/vision/regression.json').read_text(encoding='utf-8'))['source']
    diagnostic_key=(diagnostic['file'],diagnostic['page'],diagnostic['region'])
    for row in rows:
        label=row.get('id','<missing>')
        if not label or label in ids: errors.append(f'{label}: missing/duplicate ID')
        ids.add(label)
        group=row.get('group_id'); split=row.get('split'); category=row.get('category')
        if not group: errors.append(f'{label}: group_id required')
        if split not in ('development','test'): errors.append(f'{label}: split must be development or test')
        groups[group].add(split); counts[category,split]+=1
        question=row.get('question','').strip()
        if not question or question in questions: errors.append(f'{label}: empty/duplicate question')
        questions.add(question)
        if question in legacy: errors.append(f'{label}: legacy question belongs to regression, not the new holdout')
        if (row.get('reviewed') is not True or not row.get('review_method')
                or row.get('review_method') == 'unreviewed_draft' or not row.get('reviewer')):
            errors.append(f'{label}: reviewed reference required')
        if type(row.get('answerable')) is not bool: errors.append(f'{label}: answerable must be boolean')
        if row.get('answerable') and (not row.get('reference_answer') or not row.get('evidence')):
            errors.append(f'{label}: answerable item needs reference and evidence')
        if row.get('answerable') and not row.get('required_points'):
            errors.append(f'{label}: answerable item needs required_points')
        if category not in {s['name'] for s in plan['strata']}:
            errors.append(f'{label}: unknown category')
        if category=='unanswerable' and row.get('answerable'):
            errors.append(f'{label}: unanswerable category contradicts label')
        if category=='visual_layout' and not row.get('requires_visual'):
            errors.append(f'{label}: visual item must require the image')
        if row.get('answerable') and category in ('visual_layout', 'calculation_algorithm'):
            keys=row.get('answer_keys',[]); canonical=row.get('canonical_values',{})
            if not keys or not isinstance(canonical,dict) or any(k not in canonical for k in keys):
                errors.append(f'{label}: visual/calculation item needs role-aligned canonical values')
        for evidence in row.get('evidence',[]):
            if not evidence.get('sources'): errors.append(f'{label}: evidence sources required')
            for source in evidence.get('sources',[]):
                key=(source.get('file'),source.get('page'),source.get('region'))
                source_groups[key].add(group)
                bbox=source.get('bbox',[])
                valid_bbox=(isinstance(bbox,list) and len(bbox)==4
                    and all(type(x) in (float,int) and math.isfinite(x) for x in bbox)
                    and 0 <= bbox[0] < bbox[2] and 0 <= bbox[1] < bbox[3])
                file=source.get('file')
                valid_file=(isinstance(file,str) and Path(file).name==file and (ROOT/'resource'/file).is_file())
                if (not valid_file or type(key[1]) is not int or key[1]<1
                        or type(key[2]) is not int or not 1<=key[2]<=6 or not valid_bbox):
                    errors.append(f'{label}: incomplete source coordinates')
                if split=='test' and key==diagnostic_key:
                    errors.append(f'{label}: known visual diagnostic cannot become new holdout')
    for group,splits in groups.items():
        if len(splits)>1: errors.append(f'{group}: evidence family crosses development/test')
    for source,assigned in source_groups.items():
        if len(assigned)>1: errors.append(f'{source}: one source assigned to multiple groups')
    for stratum in plan['strata']:
        for split in ('development','test'):
            expected=stratum[split]; actual=counts[stratum['name'],split]
            if actual!=expected: errors.append(f"{stratum['name']}/{split}: {actual}, expected {expected}")
    if len(rows)!=plan['development_n']+plan['test_n']: errors.append('total question count does not match the plan')
    return errors


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset',type=Path)
    args=parser.parse_args()
    plan=json.loads((BASE/'experiment_plan.json').read_text(encoding='utf-8'))
    result=validate_plan(plan)
    if args.dataset:
        rows=[json.loads(s) for s in args.dataset.read_text(encoding='utf-8').splitlines() if s.strip()]
        errors=validate_dataset(rows,plan)
        result['dataset_errors']=errors
        result['dataset_ready']=not errors
        if errors:
            print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(1)
    (BASE/'source_data').mkdir(exist_ok=True)
    (BASE/'source_data'/'protocol_audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
