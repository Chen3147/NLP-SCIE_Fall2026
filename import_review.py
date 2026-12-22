"""Summarize explicit human marks without replacing model-assisted metrics."""
import argparse,csv,statistics
from pathlib import Path
import rag

def summarize(path):
    with Path(path).open(encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f))
    parsed=[];seen=set()
    for row in rows:
        identity=(row['run_id'],row['id'])
        if identity in seen: raise ValueError('重复题号')
        seen.add(identity)
        marks={}
        for field in ('human_correct','human_citation_supported'):
            v=row[field].strip().lower()
            if v not in ('','0','1','true','false'): raise ValueError(f'{row["id"]} 的评分必须为空、0/1 或 true/false')
            marks[field]=None if not v else v in ('1','true')
        if any(v is not None for v in marks.values()) and not row['reviewer'].strip(): raise ValueError('人工评分必须填写 reviewer')
        parsed.append(dict(row,**marks))
    result=[]
    for run in sorted({r['run_id'] for r in parsed}):
        test=[r for r in parsed if r['run_id']==run and r['split']=='test']
        summary={'run_id':run,'test_total':len(test)}
        for field in ('human_correct','human_citation_supported'):
            vals=[r[field] for r in test if r[field] is not None]
            summary[field+'_reviewed']=len(vals);summary[field+'_rate']=statistics.mean(vals) if vals else None
        result.append(summary)
    rag.dump(rag.ROOT/'data/human_review_summary.json',{'method':'explicit_human_marks','note':'human_correct 是已复核测试题整体正确率，包含拒答题；缺失标注不视为正确。','runs':result})
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('csv',nargs='?',default=str(rag.ROOT/'human_review.csv'));a=p.parse_args();print(summarize(a.csv))
