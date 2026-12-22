import json
import streamlit as st
import os
import pandas as pd
from course_rag.runtime import load_backend

rag = load_backend()

st.set_page_config(page_title='数据结构课程答疑', layout='wide')
st.title('数据结构 · 课程答疑')
st.caption('先检索课程讲义，再依据证据回答。未配置密钥时，可独立演示检索与出处。')

@st.cache_resource
def retriever(stamp, model): return rag.Retriever()

def show_source(hit, cited=False):
    source=hit['sources'][0]
    prefix=f"[{hit['citation_number']}] " if cited else ''
    with st.expander(f"{prefix}{source['chapter']} · PDF 第 {source['page']} 页 · 分区 {source['region']} · 相似度 {hit['score']:.3f}"):
        st.text(hit['text'])
        st.caption('证据 ID：'+hit['id'])
        st.json(hit['sources'],expanded=False)
        try:
            png,_,_=rag.vision.region_image(rag.RESOURCE,source,side=900)
            st.image(png,caption='引用分区原始图像')
        except Exception: st.warning('原始页面预览不可用，请核对资料是否移动。')

page = st.sidebar.radio('导航', ['课程答疑', '知识库状态', '实验结果'])
meta_path = rag.INDEX / 'metadata.json'
if page == '知识库状态':
    st.success('DeepSeek 密钥已配置') if os.getenv('DEEPSEEK_API_KEY') else st.info('当前为无密钥检索模式')
    st.write('资料目录：', str(rag.RESOURCE))
    if st.button('解析资料（无需模型或密钥）'):
        try:
            records, report = rag.extract(); st.success(f'提取 {len(records)} 个去重分区')
        except Exception as e: st.error(str(e))
    size = st.selectbox('切分长度（token）', [384, 128])
    if st.button('构建 / 重建向量索引'):
        try:
            with st.spinner('首次需要下载模型；正在构建索引…'): count = rag.build(size)
            st.cache_resource.clear(); st.success(f'索引完成：{count} 个片段')
        except Exception as e: st.error(f'构建失败：{e}')
    extract_path = rag.INDEX.parent / 'extraction.json'
    if extract_path.exists():
        data = json.loads(extract_path.read_text(encoding='utf-8'))
        st.dataframe([{k:v for k,v in x.items() if k!='warnings'} for x in data['report']])
        with st.expander('提取质量报告'): st.json(data['report'])
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding='utf-8'))
        st.info(f"当前索引：{len(meta['chunks'])} 个片段，切分长度 {meta['size']}，重叠 {meta['overlap']}")
elif page == '实验结果':
    st.caption('准确率和语义支持率为模型辅助评分，不能替代人工验收；召回率为页内分区级指标。')
    summaries=[]
    for p in sorted((rag.ROOT/'data').glob('evaluation*.json')):
        data=json.loads(p.read_text(encoding='utf-8'))
        if 'test' not in data: continue
        summaries.append(dict(chunk_size=data['config']['size'],threshold=data['config']['threshold'],**data['test']))
        with st.expander(p.name):
            st.dataframe([{'题号':r['id'],'问题':r['question'],'划分':r['split'],'状态':r['result']['status'],'辅助评分':r['grade'].get('correct'),'召回':r['recall_at_5']} for r in data['results']],hide_index=True)
            st.download_button('下载完整逐题记录',p.read_bytes(),p.name,'application/json',key=p.name)
    if summaries:
        st.dataframe(summaries,hide_index=True)
        st.bar_chart(pd.DataFrame(summaries).set_index('chunk_size')[['region_recall_at_5','assisted_answer_accuracy','correct_refusal_rate']])
    else: st.info('尚无实验结果。运行 python evaluate.py 后刷新。')
    report=rag.ROOT/'REPORT.html'
    if report.exists(): st.download_button('下载实验报告',report.read_bytes(),'REPORT.html','text/html')
else:
    if not meta_path.exists(): st.info('请先到“知识库状态”构建索引。')
    st.caption('示例：栈和队列有什么区别？｜折半查找需要什么条件？｜什么是稳定排序？')
    with st.form('question'):
        question = st.text_input('课程问题')
        k = st.slider('检索数量', 1, 10, int(os.getenv('TOP_K','5')))
        visual_choice = st.selectbox('图表读取', ['自动', '始终读取', '仅文字'],
            help='自动识别竖式、表格和图片例题，读取最相关的一个原图分区。可用“始终读取”读取更多相关分区，或处理未自动识别的图示。')
        submit = st.form_submit_button('查找依据并回答')
    if submit:
        try:
            with st.spinner('正在检索…'):
                engine = retriever(meta_path.stat().st_mtime_ns,rag.model_name())
                if engine.meta['fingerprint'] != rag.fingerprint(): raise ValueError('资料已变化，请重建索引')
                hits = engine.search(question, k)
                calibration=rag.INDEX/'calibration.json'
                threshold=rag.calibrated_threshold(engine.meta,k,calibration)
                result = rag.answer(question, hits, threshold,
                    visual_mode={'自动':'auto','始终读取':'always','仅文字':'off'}[visual_choice])
            st.session_state.setdefault('history', []).append({'question': question, 'result': result, 'hits':hits})
        except Exception as e: st.error(str(e))
    for turn in reversed(st.session_state.get('history', [])):
        st.subheader(turn['question']); st.write(turn['result']['answer'])
        st.caption(f"状态：{turn['result']['status']} · 生成耗时 {turn['result'].get('latency_ms',0)} ms")
        image_count=turn['result'].get('vision',{}).get('image_count',0)
        if image_count:
            st.caption(f'已结合 {image_count} 个原图分区读取图表、公式或竖式。')
        if turn['result']['status']=='answered':
            st.markdown('**答案引用**')
            for hit in turn['result']['sources']: show_source(hit,True)
        with st.expander('全部检索候选（不等于答案引用）'):
            for hit in turn['hits']: show_source(hit)
    if st.sidebar.button('清空问答记录'):
        st.session_state['history']=[]; st.rerun()
