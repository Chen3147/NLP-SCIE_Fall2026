"use strict";
const $ = id => document.getElementById(id);
const escapeHtml = value => String(value).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;");
const show = id => $(id).classList.remove("hidden");
const input = $("questionInput");
const samples = [...document.querySelectorAll(".sample-btn")];

function reset() {
  for (const id of ["statusBanner","process","evidenceSection","answerSection","subQuestionsSection","textbookSection"])
    $(id).classList.add("hidden");
  $("process").open = false;
  document.body.classList.remove("results");
  history.replaceState(null,"",location.pathname);
}
function notice(message, kind="info") {
  $("statusBanner").className="status-banner status-"+kind;
  $("statusBanner").textContent=message;
}
function pageName(id) {
  const [source, page, part] = id.split(":");
  return source.slice(-1)+" 章 · "+page+" 页 · "+part+" 段";
}
function rankList(title, ids, scores) {
  return '<section><b>'+title+' · '+ids.length+'</b><ol>'+ids.map((id,i)=>
    '<li data-chunk="'+escapeHtml(id)+'">'+pageName(id)+'<small>'+scores[i].toFixed(title.startsWith("RRF")?4:3)+'</small></li>').join("")+'</ol></section>';
}
// Emphasize the same lecture segment across all three rankings.
function highlight(id){
  for(const row of $("processBody").querySelectorAll("[data-chunk]")){
    row.classList.toggle("linked",row.dataset.chunk===id);
  }
}
$("processBody").onmouseover=event=>highlight(event.target.closest("[data-chunk]")?.dataset.chunk);
$("processBody").onmouseleave=()=>highlight(null);
function processView(t) {
  const scores=t.fused.map(id=>[t.semantic,t.lexical].reduce((score,ranking)=>{
    const position=ranking.indexOf(id);
    return position<0?score:score+1/(61+position);
  },0));
  const extra = t.added.map(pageName).join("、") || "无新增片段";
  $("processTitle").innerHTML="<b>检索过程</b><span><i>向量召回 "+t.semantic.length+"</i><i>关键词召回 "+t.lexical.length+"</i><i>知识树补入 "+t.added.length+"</i><i>邻页补入 "+t.adjacent.length+"</i></span>";
  $("processBody").innerHTML='<p>命中概念　'+escapeHtml(t.concepts.join("、") || "未匹配到已登记的概念")+
    '</p><p>知识树补查　'+extra+'</p><p>两路排名按 1 / (60 + 名次) 累加。融合后去重，保留最多 5 条主证据，再补充同节相邻片段。</p>'+
    '<div class="trace-grid">'+rankList("FAISS · 相似度",t.semantic,t.similarity)+rankList("BM25 · 得分",t.lexical,t.bm25)+rankList("RRF · 融合排名",t.fused,scores)+'</div>';
  show("process");
}
function renderEvidence(data, citations=[]) {
  const {trace, chunks, links, book} = data;
  $("evidenceHeading").textContent="讲义证据 · "+chunks.length+" 条";
  $("evidenceList").innerHTML=chunks.map((c,i)=>{
    const id="E"+(i+1);
    const claims=citations.filter(v=>v.evidence_id===id).map(v=>escapeHtml(v.claim));
    const source=trace.added.includes(c.id)?"知识树补查":trace.adjacent.includes(c.id)?"相邻片段":"融合检索";
    const lines=c.text.split("\n");
    while (lines.length>1 && lines[0].trim()===c.section.trim()) lines.shift();
    return '<details class="evidence-card" id="'+id+'" '+(i===0?'open':'')+'><summary><span class="eid">'+id+'</span><span class="location">'+escapeHtml(c.chapter)+' · 第 '+c.page+' 页</span><strong>'+escapeHtml(c.section)+'</strong>'+
      '</summary><div class="ev-meta"><span class="ev-badge">'+source+'</span>'+(!data.available || data.available.includes(c.source_id)?'<a target="_blank" rel="noopener" href="/page/'+c.source_id+'/'+c.page+'">打开讲义原页 ↗</a>':'')+'</div>'+
      (claims.length?'<div class="ev-claim">'+claims.join("　")+'</div>':'')+
      '<div class="ev-summary">'+escapeHtml(lines.join("\n"))+'</div></details>';
  }).join("");
  show("evidenceSection");
  if (links.length) {
    $("textbookList").innerHTML=links.map(c=>{
      const title=escapeHtml(c.name+" · "+c.section+" · 第 "+c.pdf_page+" 页");
      return "<li>"+(book?'<a target="_blank" rel="noopener" href="/page/book/'+c.pdf_page+'">'+title+'</a>':title)+"</li>";
    }).join("");
    show("textbookSection");
  }
}
function renderAnswer(result) {
  const panel=$("answerPanel");
  const labels={missing_conditions:"题设条件不足",insufficient_evidence:"讲义依据不足",partial:"部分可答"};
  panel.innerHTML=escapeHtml([result.answer, result.reason && labels[result.status]+" · "+result.reason].filter(Boolean).join("\n\n"))
    .replace(/\[(E\d+)\]/g,'<a class="cite-pill" href="#$1">$1</a>');
  panel.querySelectorAll("a").forEach(a=>a.onclick=()=>{const card=$(a.textContent); if(card)card.open=true;});
  show("answerSection");
  if(window.renderMathInElement) renderMathInElement(panel,{throwOnError:false,delimiters:[
    {left:"$$",right:"$$",display:true},{left:"\\[",right:"\\]",display:true},
    {left:"\\(",right:"\\)",display:false},{left:"$",right:"$",display:false}
  ]});
}
async function post(path, body) {
  const response=await fetch("/api/"+path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  if(!response.headers.get("content-type")?.includes("application/json")) throw Error("服务返回异常，请检查演示终端。");
  const data=await response.json();
  if(!response.ok) throw Error(data.error || "请求未完成。");
  return data;
}
async function submit(ask) {
  const question=input.value.trim();
  if(input.readOnly)return;
  reset();
  if(!question){input.focus(); return notice("请输入课程问题。","warn");}
  document.body.classList.add("results","busy");
  window.scrollTo(0,0);
  const controls=[$("btnAskAI"),$("btnSearchOnly"),$("btnClear"),...samples,$("historyBtn")];
  controls.forEach(b=>b.disabled=true);
  input.readOnly=true;
  notice("正在检索本地资料…");
  let data;
  try {
    data=await post("search",{question});
    questions=[question,...questions.filter(q=>q!==question)].slice(0,10);
    processView(data.trace);
    renderEvidence(data);
    const parts=question.split(/(?<=[？?；;\n])\s*/).filter(q=>q.length>=4);
    if(parts.length>1){
      $("subQuestionsList").innerHTML=parts.map((q,i)=>'<div class="subq-card">分问 '+(i+1)+'　'+escapeHtml(q)+'</div>').join("");
      show("subQuestionsSection");
    }
    notice("本地检索完成 · 首次检索耗时 "+data.trace.ms+" ms"+(ask?"　正在生成解答，可先查看下方证据。":""));
    $("statusBanner").scrollIntoView({behavior:"smooth",block:"nearest"});
    if(ask){
      const start=performance.now();
      const result=await post("ask",{question,key:$("apiKey").value.trim()});
      renderEvidence(data,result.citations);
      renderAnswer(result);
      notice("首次检索 "+data.trace.ms+" ms　·　"+(result.model||"问答")+" 用时 "+((performance.now()-start)/1000).toFixed(1)+" 秒");
      $("answerSection").scrollIntoView({behavior:"smooth",block:"nearest"});
    } else $("process").scrollIntoView({behavior:"smooth",block:"center"});
  } catch(error) {
    const msg=error instanceof TypeError?"本机服务连接失败，请检查启动窗口。":error.message;
    notice(msg+(data?" 已保留本地检索结果。":""),"warn");
    if(msg.includes("Key")) $("settings").showModal();
  } finally {
    document.body.classList.remove("busy");
    controls.forEach(b=>b.disabled=false);
    input.readOnly=false;
  }
}

const groups=[
  samples.map(b=>b.querySelector(".ask-text").textContent),
  ["禁带宽度为什么决定半导体的本征吸收边？","禁带宽度为 1.1 eV 的半导体能吸收波长 900 nm 的光吗？","非平衡载流子为什么需要用两个准费米能级来描述？"],
  ["载流子寿命和扩散长度有什么关系？","硅的本征吸收长波限是 1.1 μm，估算它的禁带宽度。","为什么 p 型半导体的多数载流子是空穴？"]
];
let group=0,questions=[];
$("shuffle").onclick=()=>{
  group=(group+1)%groups.length;
  renderSamples();
};
function renderSamples(){
  samples.forEach((b,i)=>{
    b.querySelector(".ask-text").innerHTML=escapeHtml(groups[group][i]).replace("PN 结",'<span style="white-space:nowrap">PN 结</span>');
  });
}
renderSamples();
function fill(text){
  reset();
  input.value=text;
  $("btnClear").hidden=!text;
  input.focus();
}
samples.forEach(b=>b.onclick=()=>fill(b.querySelector(".ask-text").textContent));
$("questionForm").onsubmit=e=>{e.preventDefault();submit(true);};
$("btnSearchOnly").onclick=()=>submit(false);
$("btnClear").onclick=()=>fill("");
input.oninput=()=>{$("btnClear").hidden=!input.value;};
input.onkeydown=e=>{
  if(!e.isComposing && e.key==="Enter" && (e.metaKey||e.ctrlKey)){
    e.preventDefault();submit(true);
  }
};
$("settingsBtn").onclick=()=>$("settings").showModal();
$("historyBtn").onclick=()=>{
  $("records").replaceChildren();
  if(!questions.length)$("records").textContent="还没有提问记录";
  for(const q of questions){
    const b=document.createElement("button");
    b.textContent=q;
    b.onclick=()=>{$("history").close();fill(q);};
    $("records").append(b);
  }
  $("history").showModal();
};
document.querySelectorAll(".close").forEach(b=>b.onclick=()=>b.closest("dialog").close());
document.querySelectorAll("dialog").forEach(d=>d.addEventListener("click",e=>{
  const r=d.getBoundingClientRect();
  if(e.target===d && (e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))d.close();
}));
fetch("/api/health").then(r=>r.json()).then(info=>{
  $("serviceBadge").className="service-badge badge-online";
  $("serviceBadge").textContent="本地检索就绪";
  const label = info.sample ? "示例概念笔记" : info.chapters+" 章讲义";
  $("sourceLabel").textContent=label+" · "+info.chunks+" 个片段";
  if (info.sample) $("library").title="示例按知识树锚点编号，不含讲义原文";
  else $("library").title="BGE · "+info.dimension+" 维向量";
}).catch(()=>{$("serviceBadge").textContent="本地服务未连接";});
