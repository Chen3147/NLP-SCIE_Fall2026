"""运行此文件，使用真课件测试新增定义规则，不调用付费 API。"""
import os
os.environ["HF_HUB_OFFLINE"] = "1"
from pathlib import Path
from datetime import datetime
from html import escape as e
from unittest.mock import patch
from types import SimpleNamespace
import json
import rag_core as core

ROOT = Path(__file__).resolve().parent
REPORT = ROOT / "定义规则测试报告.html"
TARGET = "一棵二叉树要满足哪些条件才能称为完全二叉树？"
EXPECTED = """二叉树满足以下条件时称为完全二叉树：
1. 至多只有最下面的两层上结点的度数可以小于2。
2. 最下一层上的结点都集中在该层最左边的若干位置上。

《第6章2025.pdf》第 15 页"""


def compare(q, refs):
    # 固定同一组检索结果，关闭规则作为对照，仅截获 SDK 参数。
    with patch("openai.OpenAI") as client:
        create = client.return_value.__enter__.return_value.responses.create
        create.return_value = SimpleNamespace(status="completed", output_text="mock", usage=None)
        with patch.object(core, "definition_answer", return_value=None):
            core.answer(q, refs, "mock")
        create.assert_called_once()
        before = create.call_args
        create.reset_mock()
        text, cost = core.answer(q, refs, "mock")
        if not create.called:
            return "直接提取", text, q == TARGET and text == EXPECTED and cost == 0
        same = create.call_count == 1 and before == create.call_args
        return ("请求一致" if same else "请求改变"), "", same and q != TARGET and text == "mock"


def boundaries(refs):
    # 固定证据，单独检查相近问法是否被错误接管。
    focus = [r for r in refs if r["source"] == "第6章2025.pdf" and r["page"] == 15]
    cases = [
        ("二叉树需要满足什么条件才能被称为完全二叉树？", refs, EXPECTED),
        ("完全二叉树有哪些特征？", refs, None),
        (TARGET + "请举例说明。", refs, None),
        (TARGET + "它与满二叉树有什么区别？", refs, None),
        (TARGET.replace("完全二叉树", "满二叉树"), refs, None),
        ("栈的基本操作有哪些？", refs, None),
        (TARGET, [r for r in refs if r not in focus], None),
    ]
    return [(q if i != 6 else "移除定义页后再次提问", core.definition_answer(q, rs) == want)
            for i, (q, rs, want) in enumerate(cases)]


def run():
    questions = [q.strip() for q in (ROOT/"新题15道.txt").read_text("utf-8-sig").splitlines() if q.strip()]
    if len(questions) != 15 or len(set(questions)) != 15 or TARGET not in questions:
        raise SystemExit("请使用含完全二叉树原题的 15 道新题。")
    history = ROOT/"评测-42025900e607"/"进度.json"
    saved = json.loads(history.read_text("utf-8-sig")) if history.exists() else []
    old = {row["question"]:row for row in saved if row["group"] == "D"}
    course = core.CourseQA(ROOT)
    rows = []
    for i,q in enumerate(questions,1):
        refs = course.search(q)
        previous = old.get(q)
        now = [(r["source"],r["page"],r["text"],r["rank"]) for r in refs]
        same = None if not previous else now == [(r["name"],r["page"],r["text"],r["rank"]) for r in previous["refs"]]
        mode, text, ok = compare(q,refs)
        if q == TARGET:
            extra = boundaries(refs)
        print(i, mode, ok, "与历史检索一致", same, flush=True)
        rows.append((q, refs, same, mode, text, ok, (previous or {}).get("answer","")))
    report(rows, extra)
    print(REPORT, extra)
    if not all(r[5] for r in rows) or not all(x[1] for x in extra):
        raise SystemExit("发现异常，请查看报告。")


def report(rows, extra):
    passed = sum(r[5] for r in rows)
    same = sum(r[2] is True for r in rows)
    unchanged = sum(r[3]=="请求一致" for r in rows)
    direct = sum(r[3]=="直接提取" for r in rows)
    html = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>知序 · 定义规则测试</title><style>
body{background:#f4f7f6;color:#163531;font:16px/1.75 'Microsoft Yahei',sans-serif;margin:32px auto;padding:0 4%;max-width:990px}
h1,h2,p{margin:8px 0}small{color:#486761}section,details{background:white;padding:14px 20px;margin:9px 0;border-radius:12px;border:1px solid #dce6e1}
summary{cursor:pointer}b{color:#086956}.bad{color:#ad3711}pre{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f7f6;padding:14px}
.stats{display:flex;flex-wrap:wrap;gap:22px}strong{display:block;font-size:26px;color:#006753}
</style>"""
    html += f"""<small>知序　/　数据结构　·　{datetime.now():%Y-%m-%d %H:%M}</small>
<h1>定义提取规则影响了哪些题？</h1>
<section class="stats"><div>按预期处理<strong>{passed}/15</strong></div><div>模型请求一致<strong>{unchanged} 题</strong></div>
<div>直接提取<strong>{direct} 题</strong></div><div>与历史 D 组检索一致<strong>{same}/15</strong></div></section>
<p>使用《新题15道.txt》真实检索 20 段并重排取 7 段。固定这 7 段，分别关闭和开启规则，检查模型、提示词、推理设置及完整输入。</p>
<p>只预期完全二叉树条件题直接提取，并逐字核对两条条件和页码。模型请求在发送前截获，未产生费用。本页不统计模型答案准确率。</p>
<h2>逐题对照</h2><small>点击题目可核对 7 段依据。历史检索对比包含文件名、页码、原文、次序和原排名。</small>"""
    for i,(q,refs,match,mode,text,ok,old) in enumerate(rows,1):
        hist = {None:"无历史记录",True:"一致",False:"有变化"}[match]
        status = mode if ok else "需检查 · "+mode
        html += f"""<details {'open' if text or not ok else ''}><summary><b class="{'bad' if not ok else ''}">{i:02}　{status}</b>　{e(q)}</summary>
<small>历史 D 组检索 · {hist}　/　关闭规则时调用模型　/　开启后 · {mode}</small>"""
        if text:
            html += f"<h3>本次直接提取</h3><pre>{e(text)}</pre>"
        if old:
            html += f"<details><summary>历史 D 组回答（仅供参考，本次未重新生成）</summary><pre>{e(old)}</pre></details>"
        for j,r in enumerate(refs,1):
            html += f"""<details><summary>{j}　{e(r['source'])}　第 {r['page']} 页　·　原排名 {r['rank']}</summary><pre>{e(r['text'])}</pre></details>"""
        html += "</details>"
    html += "<h2>额外检查</h2><p>复用完全二叉树题的证据，单独检查规则边界，不计入 15 题。仅首项预期直接提取。</p><section>"
    for q,ok in extra:
        html += ("<b>通过</b>" if ok else "<b class=bad>异常</b>")+"　"+e(q)+"<br>"
    REPORT.write_text(html+"</section></html>",encoding="utf8")


if __name__ == "__main__":
    run()

