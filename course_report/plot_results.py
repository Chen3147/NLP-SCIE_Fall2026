"""Produce report figures from committed measurements. No model/API requests."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'course_report'
os.environ.setdefault('MPLCONFIGDIR', str(ROOT / 'data' / 'report_matplotlib'))
os.environ.setdefault('XDG_CACHE_HOME', str(ROOT / 'data' / 'report_cache'))

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
from matplotlib.backends.backend_pdf import PdfPages
import numpy as np

COLORS = {'128': '#0072B2', '384': '#D55E00', 'signal': '#D55E00',
          'light': '#FBEDE5', 'ink': '#202020', 'muted': '#555555',
          'grade': '#BBC8D8', 'generation': '#405779', 'line': '#576C83'}
PROVENANCE = []
PDF_BUNDLE = None
FIGURE_NOTES = {}


def read(relative):
    path = ROOT / relative
    PROVENANCE.append({'path': relative, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
    return json.loads(path.read_text(encoding='utf-8'))


def configure():
    explicit = os.getenv('COURSE_REPORT_FONT')
    if explicit:
        font_manager.fontManager.addfont(explicit)
        name = font_manager.FontProperties(fname=explicit).get_name()
    else:
        names = {font.name for font in font_manager.fontManager.ttflist}
        name = next((s for s in ('Arial Unicode MS', 'Noto Sans CJK SC', 'Microsoft YaHei', 'SimHei') if s in names), None)
    if name is None:
        raise RuntimeError('A Chinese font is required; set COURSE_REPORT_FONT to a CJK TrueType font.')
    plt.rcParams.update({'font.family': 'sans-serif', 'font.sans-serif': [name, 'Arial', 'DejaVu Sans'],
        'font.size': 8, 'axes.titlesize': 8.5, 'axes.labelsize': 8, 'axes.spines.top': False,
        'axes.spines.right': False, 'axes.edgecolor': '#333333', 'axes.linewidth': .7,
        'text.color': COLORS['ink'], 'axes.labelcolor': COLORS['ink'],
        'xtick.color': COLORS['muted'], 'ytick.color': COLORS['muted'],
        'legend.frameon': False, 'svg.fonttype': 'none', 'pdf.fonttype': 42,
        'axes.unicode_minus': False, 'savefig.facecolor': 'white'})
    return name


def wilson(successes, n, z=1.959963984540054):
    if not isinstance(n, int) or n <= 0 or not 0 <= successes <= n:
        raise ValueError('Wilson interval requires 0 <= successes <= n and positive integer n')
    p = successes / n
    denominator = 1 + z*z/n
    center = (p + z*z/(2*n)) / denominator
    half = z * math.sqrt(p*(1-p)/n + z*z/(4*n*n)) / denominator
    lower = 0. if successes == 0 else max(0., center-half)
    upper = 1. if successes == n else min(1., center+half)
    return lower, upper


def write_rows(name, rows):
    path = OUT / 'source_data' / name
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def heading(fig, title, subtitle):
    # Paper figures carry panel labels; titles and explanations belong in the
    # separate figure legends, not in a slide-style banner inside the image.
    FIGURE_NOTES[id(fig)] = {'title': title, 'subtitle': subtitle}


def footer(fig, text):
    FIGURE_NOTES[id(fig)]['notes'] = text


def panel_label(ax, label):
    ax.text(-.15, 1.08, label, transform=ax.transAxes, fontsize=9,
            fontfamily='Arial', fontweight='bold', va='top')


def save(fig, name):
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    outside = []
    for text in fig.findobj(matplotlib.text.Text):
        if not text.get_visible() or not text.get_text():
            continue
        box = text.get_window_extent(renderer)
        if box.width and box.height and (box.x0 < -2 or box.y0 < -2 or box.x1 > fig.bbox.width+2 or box.y1 > fig.bbox.height+2):
            outside.append(text.get_text())
    if outside:
        raise RuntimeError(f'{name}: text outside canvas: {outside}')
    FIGURE_NOTES[name] = FIGURE_NOTES.pop(id(fig))
    for extension in ('png', 'svg', 'pdf'):
        path = OUT / 'figures' / f'{name}.{extension}'
        fig.savefig(path, dpi=600)
        if extension == 'svg':
            # SVG path attributes retain newline separators after trimming.
            path.write_text('\n'.join(line.rstrip() for line in path.read_text(encoding='utf-8').splitlines())+'\n', encoding='utf-8')
    if PDF_BUNDLE is not None:
        PDF_BUNDLE.savefig(fig)
    plt.close(fig)


def fig_pipeline():
    fig = plt.figure(figsize=(7.2, 3.45))
    heading(fig, '图1｜课程讲义中的证据如何到达答案', '系统结构图；不表示新增实验成绩')
    ax = fig.add_axes([.025, .035, .95, .93]); ax.set(xlim=(-.02, 1.02), ylim=(-.14, 1.15)); ax.axis('off')
    boxes = [(.01,.62,.27,.27,'PDF 讲义\n单页 / 六宫格分区'),
             (.365,.62,.27,.27,'分词切分、精确去重\n保留全部原始出处'),
             (.72,.62,.27,.27,'BGE + FAISS\n检索 top-k 证据'),
             (.72,.08,.27,.28,'整题相似度门控\n不足时直接拒答'),
             (.365,.08,.27,.28,'文字 + 按需原图\n竖式、图表、填空'),
             (.01,.08,.27,.28,'DeepSeek 生成与引用校验\n答案 + PDF 页码 / 分区')]
    for x,y,w,h,label in boxes:
        ax.add_patch(FancyBboxPatch((x,y),w,h,boxstyle='round,pad=.012,rounding_size=.025',
            facecolor=COLORS['light'] if '原图' in label else '#F3F7FC',
            edgecolor=COLORS['384'] if '原图' in label else COLORS['line'],linewidth=.8))
        ax.text(x+w/2,y+h/2,label,ha='center',va='center',fontsize=8.4,linespacing=1.7)
    for start,end in [((.29,.75),(.35,.75)),((.645,.75),(.705,.75)),((.855,.60),(.855,.38)),
                      ((.705,.22),(.65,.22)),((.35,.22),(.295,.22))]:
        ax.add_patch(FancyArrowPatch(start,end,arrowstyle='-|>',mutation_scale=11,color=COLORS['line'],linewidth=1.1))
    ax.text(.855,1.07,'用户问题',ha='center',va='center',fontsize=8,
            bbox={'boxstyle':'round,pad=.4','fc':'white','ec':COLORS['line']})
    ax.add_patch(FancyArrowPatch((.855,1.0),(.855,.91),arrowstyle='-|>',mutation_scale=11,color=COLORS['line']))
    ax.text(.675,.34,'通过',ha='center',fontsize=6.8,color=COLORS['ink'])
    ax.add_patch(FancyArrowPatch((.855,.065),(.855,-.055),arrowstyle='-|>',mutation_scale=10,color=COLORS['muted']))
    ax.text(.855,-.1,'未通过：拒答',ha='center',va='center',fontsize=7,color=COLORS['muted'])
    footer(fig, '原图与文字共享证据 ID；图片读取补充文字抽取遗漏的布局信息。\n视觉案例与历史文字评测分开报告，不把单例推广为整体图像识别准确率。')
    save(fig,'fig01_pipeline')


def fig_quality(rows):
    fig, axes = plt.subplots(1,3,figsize=(7.2,2.35))
    fig.subplots_adjust(left=.11,right=.985,bottom=.25,top=.80,wspace=.65)
    heading(fig,'图2｜两种切分长度的历史测试结果','同一批 40 题；图像读取加入前的文字问答流程')
    exports=[]
    specs=[('evidence','Evidence recall@5'),('correct','Answer accuracy'),('refusal','Correct refusal')]
    for letter,ax,(kind,title) in zip('abc',axes,specs):
        for y,size in [(1,128),(0,384)]:
            selected=[r for r in rows if r['size']==size and r['split']=='test' and r['answerable']==(kind!='refusal')]
            if kind=='evidence' and any(r['recall_at_5'] not in (0,1) for r in selected):
                raise ValueError('Fractional per-question recall needs a grouped bootstrap, not binomial Wilson intervals.')
            values=[r['recall_at_5']==1 if kind=='evidence' else
                    r['grade']['correct'] if kind=='correct' else r['result']['status']=='refused' for r in selected]
            successes=sum(values); n=len(values); low,high=wilson(successes,n); p=successes/n
            ax.errorbar(p*100,y,xerr=np.maximum(np.array([[p-low],[high-p]]),0)*100,fmt='o' if size==128 else 's',
                color=COLORS[str(size)],capsize=3,markersize=6,elinewidth=1.2)
            ax.text(min(p*100,98),y+.22,f'{successes}/{n}',ha='center',fontsize=8)
            exports.append({'chunk_size':size,'metric':kind,'successes':successes,'n':n,
                            'estimate':p,'wilson_lower':low,'wilson_upper':high})
        ax.set(title=title,xlim=(60,103),ylim=(-.5,1.65),yticks=[0,1],yticklabels=['384','128'],xlabel='Rate (%)')
        ax.set_xticks([60,80,100]);panel_label(ax,letter)
    axes[0].set_ylabel('Chunk size (tokens)')
    footer(fig,'误差线：逐题二项模型的 95% Wilson 描述区间；共享题集，非独立重复运行。\n可回答题 n=28，应拒答题 n=12；答案分数来自同模型辅助评分，最终记录包含一次失败项补跑。')
    write_rows('fig02_quality.csv',exports); save(fig,'fig02_text_results')


def fig_efficiency(summary, rows):
    fig, axes=plt.subplots(1,2,figsize=(7.2,2.9))
    fig.subplots_adjust(left=.09,right=.98,bottom=.22,top=.85,wspace=.48)
    heading(fig,'图3｜把用户生成成本与实验评分成本分开','消耗来自原始 API usage；延迟只覆盖历史记录的最终一次生成流程')
    costs=[];latencies=[]
    for x,run in enumerate(sorted(summary['runs'],key=lambda r:r['config']['size'])):
        size=run['config']['size'];gen=sum(run[s]['generation_tokens'] for s in ('dev','test'))
        grade=sum(run[s]['grading_tokens'] for s in ('dev','test'))
        axes[0].bar(x,gen/1000,width=.5,color=COLORS['generation'],label='Generation' if x==0 else None)
        axes[0].bar(x,grade/1000,bottom=gen/1000,width=.5,color=COLORS['grade'],edgecolor='white',linewidth=.4,label='Grading' if x==0 else None)
        axes[0].text(x,(gen+grade)/1000+2,f'{(gen+grade)/1000:.1f}k',ha='center',fontsize=8)
        costs.append({'chunk_size':size,'generation_tokens':gen,'grading_tokens':grade,'total_tokens':gen+grade})
        selected=[r for r in rows if r['size']==size and r['split']=='test' and r['result']['request_attempts']>0]
        times=np.array([r['result']['latency_ms'] for r in selected])/1000
        p50,p95=np.quantile(times,[.5,.95])
        axes[1].plot([p50,p95],[x,x],color=COLORS[str(size)],linewidth=2)
        axes[1].scatter([p50,p95],[x,x],marker='o',s=[35,18],color=COLORS[str(size)])
        axes[1].annotate(f'P50 {p50:.2f}s', (p50,x),xytext=(0,10),textcoords='offset points',ha='center',fontsize=7)
        axes[1].annotate(f'P95 {p95:.2f}s', (p95,x),xytext=(0,-18),textcoords='offset points',ha='center',fontsize=7)
        latencies.append({'chunk_size':size,'n_requests_with_latency':len(times),'p50_final_generation_s':p50,'p95_final_generation_s':p95})
    axes[0].set(xticks=[0,1],xticklabels=['128','384'],ylabel='Tokens (×10³)',xlabel='Chunk size (tokens)',ylim=(0,110),title='API consumption')
    axes[0].legend(loc='upper left',ncol=2,fontsize=7,columnspacing=1)
    axes[1].set(yticks=[0,1],yticklabels=[f"{r['chunk_size']} (n={r['n_requests_with_latency']})" for r in latencies],ylim=(-.65,1.65),xlim=(0,max(r['p95_final_generation_s'] for r in latencies)*1.4),
                xlabel='Generation latency (s)',title='Generation latency')
    for ax,letter in zip(axes,'ab'):panel_label(ax,letter)
    footer(fig,'Token 含已知失败与重试消耗；开发集、测试集及评分相加共 153,722 token。\n延迟排除生成前直接拒答题，各配置准入题集合不同，未作配对速度优劣比较。\n此处不是端到端延迟；历史记录未累计前次失败耗时，不能据此比较冷启动。')
    write_rows('fig03_cost.csv',costs);write_rows('fig03_latency.csv',latencies);save(fig,'fig03_cost_latency')


def macro_f1(truth,prediction):
    scores=[]
    for label in (False,True):
        tp=sum(t==label and p==label for t,p in zip(truth,prediction))
        fp=sum(t!=label and p==label for t,p in zip(truth,prediction))
        fn=sum(t==label and p!=label for t,p in zip(truth,prediction))
        scores.append(2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else 0)
    return sum(scores)/2


def fig_gate(before,after,rows,summary):
    fig,axes=plt.subplots(1,2,figsize=(7.2,2.9))
    fig.subplots_adjust(left=.09,right=.98,bottom=.25,top=.80,wspace=.42)
    heading(fig,'图4｜检索到了证据，还需要把证据保留下来','历史开发集上的机制检查；阈值曲线只使用开发标签')
    values=[[before['region_recall_at_5'],before['context_region_recall']],
            [after['region_recall_at_5'],after['context_region_recall']]]
    exports=[]
    for offset,(name,color,vals) in enumerate(zip(['Chunk filter','Query gate'],[COLORS['128'],COLORS['384']],values)):
        x=np.array([0,1])+(offset-.5)*.27
        axes[0].bar(x,np.array(vals)*100,width=.26,color=color,label=name,
                    hatch='//' if offset==0 else '',edgecolor='white',linewidth=.4)
        for xx,v in zip(x,vals):axes[0].text(xx,v*100+2,f'{v:.1%}',ha='center',fontsize=7)
        for metric,v in zip(['retrieved_region_recall','context_region_recall'],vals):
            exports.append({'method':name,'metric':metric,'estimate':v,'answerable_dev_n':12})
    axes[0].set(xticks=[0,1],xticklabels=['Retrieved','Admitted context'],ylim=(0,110),yticks=[0,25,50,75,100],ylabel='Evidence recall (%)')
    axes[0].legend(loc='upper center',bbox_to_anchor=(.5,1.22),ncol=2,fontsize=7)
    curves=[]
    for size in (128,384):
        dev=[r for r in rows if r['size']==size and r['split']=='dev']
        truth=[r['answerable'] for r in dev]
        xs=np.arange(0,1.001,.01)
        ys=[macro_f1(truth,[bool(r['hits']) and r['hits'][0]['score']>=t for r in dev]) for t in xs]
        axes[1].plot(xs,ys,color=COLORS[str(size)],label=f'{size} tokens',linewidth=1.4,
                     linestyle='--' if size==128 else '-')
        chosen=next(r['config']['threshold'] for r in summary['runs'] if r['config']['size']==size)
        value=ys[round(chosen*100)]
        axes[1].scatter([chosen],[value],color=COLORS[str(size)],s=25,marker='o' if size==128 else 's')
        axes[1].annotate(f'{chosen:.2f}',(chosen,value),xytext=(-22 if size==384 else 18,-18),textcoords='offset points',ha='center',fontsize=7)
        curves.extend({'chunk_size':size,'threshold':round(float(t),2),'dev_admission_macro_f1':y,'dev_n':20} for t,y in zip(xs,ys))
    axes[1].set(xlabel='Top-1 similarity threshold',ylabel='Admission macro-F1',xlim=(0,1),ylim=(0,1.08))
    axes[1].legend(loc='lower left',fontsize=7)
    for ax,letter in zip(axes,'ab'):panel_label(ax,letter)
    footer(fig,'a：384-token 历史机制对照，可回答开发题 n=12；整题门控保留 top-k 中较低分的定义片段。\nb：每组开发题 n=20；曲线衡量是否准入生成，不代表模型已经正确回答；测试标签未用于选阈值。')
    write_rows('fig04_context.csv',exports);write_rows('fig04_thresholds.csv',curves);save(fig,'fig04_evidence_gate')


def fig_visual(visual,fixture):
    import pymupdf as fitz
    source=fixture['source'];path=ROOT/'resource'/source['file']
    PROVENANCE.append({'path':str(path.relative_to(ROOT)),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
    with fitz.open(path) as doc:
        clip=fitz.Rect(source['bbox']);pix=doc[source['page']-1].get_pixmap(matrix=fitz.Matrix(1400/max(clip.width,clip.height),1400/max(clip.width,clip.height)),clip=clip,alpha=False)
        image=np.frombuffer(pix.samples,dtype=np.uint8).reshape(pix.height,pix.width,pix.n)
    # Keep the question and both complete vertical calculations, with no
    # changes to brightness, contrast, digits or their relative positions.
    image=image[int(image.shape[0]*.425):int(image.shape[0]*.65)]
    fig=plt.figure(figsize=(7.2,3.65))
    heading(fig,'图5｜竖式答案在图里，纯文字证据里没有','单个已定位案例 n=1；相同问题、相同检索候选，不是总体 OCR 准确率')
    ax=fig.add_axes([.055,.37,.89,.57]);ax.imshow(image,interpolation='none');ax.axis('off')
    ax.text(0,1.03,'a',transform=ax.transAxes,fontsize=9,fontfamily='Arial',weight='bold')
    for x,width,letter,title,text,color in [(.055,.41,'b','Text only (893 tokens)','Refused:\nnumeric evidence missing.',COLORS['128']),
                                    (.535,.41,'c','Text + image (1949 tokens)','Intermediate sum: 10088\nShift address: 0088\nBoundary address: 6092',COLORS['384'])]:
        box=fig.add_axes([x,.075,width,.20]);box.axis('off')
        box.plot([0,1],[.94,.94],color=color,lw=1.6,transform=box.transAxes)
        box.text(0,1.12,letter,fontfamily='Arial',weight='bold',fontsize=9,transform=box.transAxes)
        box.text(0,.78,title,color=COLORS['ink'],fontsize=8,transform=box.transAxes)
        box.text(0,.31,text,va='center',fontsize=7.8,linespacing=1.35,transform=box.transAxes)
    footer(fig,'来源：第9章_查找，PDF 第10页、分区5。仅裁剪分区纵向 42.5%–65%，未修改图像内容。\n参考值由助理直接对照原图核验；两种输入的系统说明也有版本差异，严格视觉消融应统一提示词后另测。')
    write_rows('fig05_case.csv',[{'mode':r['label'],'status':r['result']['status'],
        'total_tokens':r['result']['usage']['total_tokens'],'image_count':r['result'].get('vision',{}).get('image_count',0)} for r in visual['runs']])
    save(fig,'fig05_visual_case')


def main():
    global PDF_BUNDLE
    PROVENANCE.clear()
    FIGURE_NOTES.clear()
    (OUT/'figures').mkdir(exist_ok=True);(OUT/'source_data').mkdir(exist_ok=True)
    font=configure()
    summary=read('benchmarks/full/summary.json')
    row_path=ROOT/'benchmarks/full/results.jsonl'
    PROVENANCE.append({'path':str(row_path.relative_to(ROOT)),'sha256':hashlib.sha256(row_path.read_bytes()).hexdigest()})
    rows=[json.loads(line) for line in row_path.read_text(encoding='utf-8').splitlines()]
    before=read('benchmarks/baseline.json');after=read('benchmarks/after.json')
    visual=read('benchmarks/vision/results.json');fixture=read('benchmarks/vision/regression.json')
    assert len(rows)==120 and len({(r['size'],r['id']) for r in rows})==120
    assert {(r['size'],r['split']) for r in rows}=={(128,'dev'),(128,'test'),(384,'dev'),(384,'test')}
    with PdfPages(OUT/'figures'/'report_figures.pdf') as bundle:
        PDF_BUNDLE=bundle
        fig_pipeline();fig_quality(rows);fig_efficiency(summary,rows);fig_gate(before,after,rows,summary);fig_visual(visual,fixture)
    PDF_BUNDLE=None
    a={r['id']:r for r in rows if r['size']==128 and r['split']=='test' and r['answerable']}
    b={r['id']:r for r in rows if r['size']==384 and r['split']=='test' and r['answerable']}
    assert a.keys()==b.keys()
    discordant_a=sum(bool(a[k]['grade']['correct']) and not b[k]['grade']['correct'] for k in a)
    discordant_b=sum(bool(b[k]['grade']['correct']) and not a[k]['grade']['correct'] for k in a)
    n=discordant_a+discordant_b
    p=min(1.,2*sum(math.comb(n,i) for i in range(min(discordant_a,discordant_b)+1))/2**n) if n else 1.
    (OUT/'source_data'/'paired_accuracy.json').write_text(json.dumps({'n_answerable_pairs':len(a),
        'only_128_correct':discordant_a,'only_384_correct':discordant_b,
        'exact_mcnemar_two_sided_p':p,'interpretation':'historical question-level paired comparison; no significant superiority claim'},indent=2)+'\n')
    manifest={'backend':'Python/matplotlib','matplotlib_version':matplotlib.__version__,'font':font,
        'new_paid_api_requests':0,'inputs':PROVENANCE,
        'figure_scope':'historical text experiments + one visual diagnostic; planned v2 experiments not plotted as measured',
        'intervals':'95% Wilson descriptive intervals over existing questions; no repeated-seed or grouped uncertainty claims',
        'exports':['PNG 600dpi','SVG with editable annotations','PDF with embedded TrueType annotations'],
        'style':{'width_mm':182.88,'base_font_pt':8,'panel_letter_pt':9,'palette':COLORS,
                 'titles_and_legends':'external FIGURE_CAPTIONS.md','image_content':'original document crop, not editable text'},
        'figure_notes': FIGURE_NOTES,
        'visual_crop':{'region':fixture['source'],'vertical_fraction':[.425,.65],'adjustments':'none'},
        'figures':[p.name for p in sorted((OUT/'figures').glob('*.png'))]}
    (OUT/'source_data'/'figure_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('Generated five figures from measured data, with zero new model requests.')


if __name__=='__main__':
    main()
