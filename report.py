"""Build an auditable HTML report and a human-review CSV from actual runs."""
import csv, html, json, shutil
from pathlib import Path
import rag

def export_runs(runs):
    """Publish compact inspectable results without local paths or credentials."""
    folder=rag.ROOT/'benchmarks/full'
    folder.mkdir(parents=True,exist_ok=True)
    summaries=[]; rows=[]
    for run in runs:
        first_path=rag.ROOT/f"data/first_pass_{run['config']['size']}.json"
        first=json.loads(first_path.read_text(encoding='utf-8')) if first_path.exists() else None
        summary={k:run[k] for k in ('run_id','config','dev','test')}
        if first and first['run_id']==run['run_id']:
            summary['first_pass']={k:first[k] for k in ('dev','test')}
            summary['initial_errors']=[{'id':r['id'],'result':r['result']} for r in first['results'] if r['result']['status']=='error']
        summaries.append(summary)
        for r in run['results']:
            value={k:v for k,v in r.items() if k not in ('hits','evidence')}
            value.update(size=run['config']['size'],run_id=run['run_id'],
                         hits=[{k:v for k,v in h.items() if k!='text'} for h in r['hits']],
                         gold_sources=[e.get('sources',[]) for e in r['evidence']])
            rows.append(json.dumps(value,ensure_ascii=False))
    rag.dump(folder/'summary.json',{'runs':summaries,
        'total_tokens':sum(r[s]['total_tokens'] for r in runs for s in ('dev','test')),
        'api_requests':sum(r[s]['api_requests'] for r in runs for s in ('dev','test'))})
    (folder/'results.jsonl').write_text('\n'.join(rows)+'\n',encoding='utf-8')

def generate():
    runs=[json.loads(p.read_text(encoding='utf-8')) for p in sorted((rag.ROOT/'data').glob('evaluation_*.json'))]
    if len(runs)<2: raise ValueError('需要两组完整实验')
    if any(len(r['results'])!=60 for r in runs): raise ValueError('实验未完成')
    export_runs(runs)
    def selection(run):
        d=run['dev']
        return ((d['assisted_answer_accuracy'] or 0)+(d['correct_refusal_rate'] or 0)+(d['assisted_citation_support_rate'] or 0), d['region_recall_at_5'], -run['config']['size'])
    best=max(runs,key=selection)
    size=best['config']['size']
    shutil.copytree(rag.ROOT/f'data/index_{size}',rag.INDEX,dirs_exist_ok=True)
    rag.dump(rag.INDEX/'calibration.json',dict(best['config'],selection='development_metrics_only'))
    previous={}
    review_path=rag.ROOT/'human_review.csv'
    if review_path.exists():
        with review_path.open(encoding='utf-8-sig',newline='') as f:
            previous={(r['run_id'],r['id']):r for r in csv.DictReader(f)}
    with review_path.open('w',encoding='utf-8-sig',newline='') as f:
        fields=['run_id','chunk_size','id','split','question','reference_answer','answer','status','assisted_correct','assisted_citation_supported','human_correct','human_citation_supported','reviewer','notes']
        writer=csv.DictWriter(f,fieldnames=fields,lineterminator='\n');writer.writeheader()
        for run in runs:
            for r in run['results']:
                old=previous.get((run['run_id'],r['id']),{})
                writer.writerow({'run_id':run['run_id'],'chunk_size':run['config']['size'],'id':r['id'],'split':r['split'],'question':r['question'],'reference_answer':r['reference_answer'],'answer':r['result']['answer'],'status':r['result']['status'],'assisted_correct':r['grade'].get('correct'),'assisted_citation_supported':r['grade'].get('citation_supported'),**{k:old.get(k,'') for k in ['human_correct','human_citation_supported','reviewer','notes']}})
    esc=lambda x:html.escape(str(x))
    body=['<h1>数据结构课程答疑 · 实验报告</h1>','<p>实际调用 DeepSeek 的两组实验，各 60 题，共 120 次问答流程。20 题开发集用于阈值与配置选择，40 题测试集用于最终报告。不是模拟数据。</p>',f'<p>依据开发集指标之和（答案准确率、正确拒答率、引用支持率），选择 <b>{size} token</b>，阈值 <b>{best["config"]["threshold"]}</b>。并列时先比较开发集召回率，再选较小片段。测试集不参与选择。</p>','<h2>方法与限制</h2>','<p>课程资料为 9 份 PDF、234 页；版面按单页或六宫格解析。Embedding 为 BGE-small-zh-v1.5，CPU，归一化向量，FAISS 内积检索，top-k=5，overlap=32。两组使用相同问题、语料、提示词和模型，temperature=0，关闭思考模式。</p>','<p>参考答案由助理对照课程原文整理，属于助理核验，并非教师人工标注。答案准确率和引用支持率由同一个 DeepSeek 模型辅助评分，存在共同偏差，不能作为人工评分宣称。human_review.csv 留有独立人工复核栏。拒答率和引用 ID 有效率由程序计算。召回按原文页内分区衡量，命中分区不保证包含全部所需语义。</p>','<p>60 题是小规模课程样本，覆盖不均；题型以概念和简单推导为主。复杂图示、公式、跨页完整算法、重复文档、相关却不足的证据仍可能失败。模型服务随时间变化，temperature=0 也不保证完全复现。Token 分别统计答案生成、辅助评分及二者合计；断点重试已消耗的用量会保留。</p>','<h2>测试集结果</h2>','<table><tr><th>指标</th>'+''.join(f'<th>{r["config"]["size"]} token</th>' for r in runs)+'</tr>']
    total_tokens=sum(r[split]['total_tokens'] for r in runs for split in ('dev','test'))
    total_requests=sum(r[split]['api_requests'] for r in runs for split in ('dev','test'))
    retries=sum(len(row.get('previous_failures',[])) for r in runs for row in r['results'])
    body.insert(2,f'<p>本轮累计 API 请求 <b>{total_requests}</b> 次，生成与评分合计 <b>{total_tokens:,}</b> token，包含断点重试的已知用量。重试前失败记录数：{retries}，详见 benchmarks/full/summary.json 与 results.jsonl。</p>')
    labels={'region_recall_at_5':'分区 Recall@5','assisted_answer_accuracy':'模型辅助答案准确率','assisted_citation_support_rate':'模型辅助引用支持率','citation_id_valid_rate':'程序引用 ID 有效率','correct_refusal_rate':'应拒答题正确拒答率','false_refusal_rate':'可回答题误拒答率','service_errors':'服务错误数','grading_errors':'辅助评分失败数','mean_latency_ms':'平均生成耗时 ms','mean_context_chars':'平均上下文字符数','generation_tokens':'生成流程累计 token','grading_tokens':'评分流程累计 token','total_tokens':'累计总 token','api_requests':'累计 API 请求数'}
    for key,label in labels.items():
        body.append('<tr><td>'+label+'</td>'+''.join('<td>'+esc(round(r['test'][key],4) if isinstance(r['test'][key],float) else r['test'][key])+'</td>' for r in runs)+'</tr>')
    body+=['</table>','<h2>错误与拒答案例</h2>']
    cases=[]
    for run in runs:
        for r in run['results']:
            if r['answerable'] and (r['result']['status']!='answered' or r['grade'].get('correct') is False or r['grade'].get('citation_supported') is False): cases.append((run,r))
    if len(cases)<3:
        cases.extend((best,r) for r in best['results'] if not r['answerable'] and r['result']['status']=='refused')
    for number,(run,r) in enumerate(cases[:6],1):
        if r['result']['status']=='refused' and r['answerable']:
            cause='可回答问题被拒答。'
            if not r['hits'] or r['hits'][0]['score']<r['threshold']: cause+='最高检索分数低于开发集阈值，拒答发生在生成之前；说明相关度阈值会造成误拒答。'
            else: cause+='检索通过阈值，但模型判断当前片段不足。应检查切分是否截断定义、是否漏检关键段落。'
        elif not r['answerable']: cause='合理拒答：缺少题目条件或课程资料中无所求依据。此例反映系统边界，并非回答错误。'
        elif r['recall_at_5']<1: cause='至少一个标准证据分区未进入前五条，检索遗漏可能造成回答不完整。还需检查同义证据是否被标准标注漏记。'
        else: cause='已命中标准分区，辅助评分仍发现答案或引用问题；可能是片段截断、推导过度或评分器误判，不能仅用召回证明回答正确。'
        sources=[f"{h['sources'][0]['file']}，PDF 第 {h['sources'][0]['page']} 页，分区 {h['sources'][0]['region']}，score={h['score']:.3f}" for h in r['hits']]
        body.extend([f'<h3>{number}. {esc(r["id"])} · {run["config"]["size"]} token</h3>',f'<p><b>问题：</b>{esc(r["question"])}</p>',f'<p><b>实际回答：</b>{esc(r["result"]["answer"])}</p>',f'<p><b>参考答案：</b>{esc(r["reference_answer"])}</p>',f'<p><b>分析：</b>{cause}</p>',f'<p><b>辅助评分理由：</b>{esc(r["grade"].get("reason","按状态判断"))}</p>',f'<details><summary>检索来源</summary><pre>{esc(chr(10).join(sources))}</pre></details>','<p><b>改进：</b>增加同义表述及困难负例；按题型校准拒答；在独立开发集验证邻接片段扩展或重排序。不得根据本测试集反复调参后继续声称其是独立测试。</p>'])
    body+=['<h2>完整性与可复现性</h2>', '<p>逐题原始答案、证据、引用、评分理由和 token 用量保存于 data/evaluation_128.json 与 data/evaluation_384.json。data/experiments 按配置摘要保存断点记录；相同配置重跑复用成功项，失败项重试。配置摘要包含题集哈希、语料哈希、模型和 Prompt 版本。</p>','<h2>开发集统计及配置</h2>','<pre>'+esc(json.dumps([{'config':r['config'],'dev':r['dev']} for r in runs],ensure_ascii=False,indent=2))+'</pre>']
    document='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>课程 RAG 实验报告</title><style>body{font:16px/1.8 system-ui;max-width:1050px;margin:40px auto;padding:24px;color:#17243b;background:#f8fafc}h1,h2{color:#164b75}table{border-collapse:collapse;width:100%;background:white}td,th{border:1px solid #ccd7e3;padding:9px;text-align:left}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#eaf0f5;padding:16px}h3{margin-top:32px}details{background:white;padding:12px}</style>'+''.join(body)+'</html>'
    (rag.ROOT/'REPORT.html').write_text(document,encoding='utf-8')
    print('selected_size',size,'threshold',best['config']['threshold'])

if __name__=='__main__': generate()
