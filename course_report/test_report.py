"""Small offline checks for statistical bounds and holdout contamination."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from course_report.check_protocol import validate_dataset, validate_plan
from course_report.plot_results import wilson

BASE = Path(__file__).resolve().parent


def test_wilson_preserves_endpoints_and_known_interval():
    assert wilson(0,12)[0] == 0
    assert wilson(12,12)[1] == 1
    low, high = wilson(27,28)
    assert low == pytest.approx(.822878, abs=1e-5)
    assert high == pytest.approx(.993667, abs=1e-5)
    with pytest.raises(ValueError):
        wilson(1,0)
    with pytest.raises(ValueError):
        wilson(13,12)


def small_plan():
    return {'development_n':1, 'test_n':1,
            'strata':[{'name':'text_concept','development':1,'test':1}]}


def reviewed_item(id, split, group, region):
    return {'id':id,'split':split,'group_id':group,'category':'text_concept',
        'question':f'New diagnostic question {id}', 'answerable':True,
        'reference_answer':'Verified definition', 'required_points':['Definition'],
        'reviewed':True,'review_method':'independent_source_check','reviewer':'reviewer-1',
        'evidence':[{'sources':[{'file':'第1章_绪论.pdf','page':1,'region':region,'bbox':[0,0,100,100]}]}]}


def test_frozen_plan_remains_design_and_request_cap_is_explicit():
    plan=json.loads((BASE/'experiment_plan.json').read_text())
    audit=validate_plan(plan)
    assert audit['main_generation_request_cap'] == 270
    assert audit['new_api_requests'] == 0
    assert audit['status'] == 'design_valid_not_executed'


def test_same_evidence_family_cannot_cross_splits():
    rows=[reviewed_item('a','development','family-a',1),
          reviewed_item('b','test','family-b',2)]
    assert validate_dataset(rows,small_plan()) == []
    rows[1]['group_id']='family-a'
    assert any('crosses development/test' in e for e in validate_dataset(rows,small_plan()))


def test_draft_review_and_invalid_coordinates_are_rejected():
    rows=[reviewed_item('a','development','family-a',1),
          reviewed_item('b','test','family-b',2)]
    invalid=deepcopy(rows)
    invalid[1]['reviewed']='true'
    invalid[1]['evidence'][0]['sources'][0]['bbox']=[0,0,float('nan'),100]
    errors=validate_dataset(invalid,small_plan())
    assert any('reviewed reference' in e for e in errors)
    assert any('source coordinates' in e for e in errors)
    invalid=deepcopy(rows)
    invalid[1]['category']='visual_layout'
    invalid[1]['requires_visual']=True
    assert any('canonical values' in e for e in validate_dataset(invalid,small_plan()))
