from evaluate import evidence_recall
from rag import chunks
import rag
from evaluate import calibrate, macro_f1
import pytest

def test_recall_does_not_count_duplicates():
    s={'file':'a.pdf','page':2,'region':3}
    assert evidence_recall([{'sources':[s]}, {'sources':[s]}],[s]) == 1
    assert evidence_recall([], [s]) == 0
    assert evidence_recall([], []) is None

def test_invalid_chunk_parameters():
    with pytest.raises(ValueError): chunks([],None,32,32)

def test_chunk_offsets_preserve_code():
    class Tokenizer:
        def __call__(self,text,**kwargs): return {'offset_mapping':[(i,i+1) for i in range(len(text))]}
    text='for(i=0;i<8;i++) {\n  a[i]=i;\n}'
    result=chunks([{'id':'x','text':text,'sources':[]}],Tokenizer(),16,3)
    assert all(len(r['text'])<=16 for r in result)
    assert result[-1]['text'].endswith('}')

def test_citation_validation_and_numbering():
    hits=[{'id':'a','text':'证据','sources':[]}]
    value=rag.parse_answer({'status':'answered','claims':[{'text':'结论','citation_ids':['a','a']}]},hits)
    assert value['answer']=='结论 [1]'
    assert len(value['sources'])==1
    for ids in [[],['invented'],[{}]]:
        with pytest.raises(ValueError): rag.parse_answer({'status':'answered','claims':[{'text':'结论','citation_ids':ids}]},hits)

def test_refusal_is_not_service_error():
    assert rag.parse_answer({'status':'refused','reason':'缺少图'},[])['status']=='refused'
    with pytest.raises(ValueError): rag.parse_answer({'status':'refused'},[])

def test_threshold_never_uses_test_labels():
    rows=[{'id':'a','split':'dev','answerable':True},{'id':'b','split':'dev','answerable':False},{'id':'c','split':'test','answerable':True}]
    hits={'a':[{'score':.7}],'b':[{'score':.3}],'c':[{'score':.9}]}
    first=calibrate(rows,hits)
    rows[-1]['answerable']=False
    assert first==calibrate(rows,hits)
    assert macro_f1([True,False],[True,False])==1

def test_no_key_does_not_call_api(monkeypatch):
    monkeypatch.delenv('DEEPSEEK_API_KEY',raising=False)
    monkeypatch.setattr(rag,'json_request',lambda *a,**k:pytest.fail('unexpected API call'))
    assert rag.answer('问题',[])['status']=='retrieval_only'

def test_invalid_reply_retries_once(monkeypatch):
    monkeypatch.setenv('DEEPSEEK_API_KEY','test-placeholder')
    monkeypatch.setenv('ANSWER_REPAIR_ATTEMPTS','1')
    calls=[]
    def request(*args,**kwargs): calls.append(1); return {'status':'answered','claims':[]},{}
    monkeypatch.setattr(rag,'json_request',request)
    result=rag.answer('问题',[{'id':'a','text':'证据','score':1,'sources':[]}],0)
    assert result['status']=='error' and len(calls)==2
