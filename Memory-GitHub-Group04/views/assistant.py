import random
from unicodedata import normalize
from uuid import uuid4

import streamlit as st

from core.llm import ModelError, generate, validate_feedback, validate_question
from core.local_model import MODEL_LABEL, installed
from core.memory import schedule


def lookup_mistaken_choice(choice, vocabulary, fallback):
    def normalized(value):
        return "".join(normalize("NFKC", value).casefold().split())

    key = normalized(choice)
    if not key:
        return []
    matches = [w for w in vocabulary if key in (normalized(w["word"]), normalized(w["meaning"]))]
    if matches:
        return matches
    return [w for w in fallback if key in (normalized(w["word"]), normalized(w["meaning"]))]


def assistant(db, profile, vocabulary, today, config, current_book):
    st.title("智能学习助手")
    user = profile["id"]
    book = current_book["id"]
    memories = db.memories(user, today, book)
    by_id = {m["id"]: m for m in memories}
    weakest = schedule(memories, today, 5)
    ordered = weakest + [w for w in vocabulary if w["id"] not in {m["id"] for m in weakest}]
    ready = installed() if config.local else bool(config.base and config.model)
    if config.local:
        st.caption(f"当前模型：{MODEL_LABEL}。在本机生成，无需访问密钥。")
    if not ready:
        st.info("请在「系统设置」检查本地模型或填写远程模型服务配置。")
    mode = st.radio("学习任务", ["出题", "例句", "错题讲解", "学习反馈"], horizontal=True)
    data = {}
    word = None
    if mode == "错题讲解":
        mistakes = db.mistakes(user, book)
        if not mistakes:
            st.info("完成一次练习，答错的题目会出现在此处。")
            return
        index = st.selectbox("选择错题", range(len(mistakes)),
                             format_func=lambda i: f"{mistakes[i]['day']} · {mistakes[i]['word']}")
        word = mistakes[index]
        data.update(用户选择=word["submitted"], 正确答案=word["expected"])
        st.write(f"你选择了「{word['submitted']}」。正确答案是「{word['expected']}」。")
        matches = lookup_mistaken_choice(word["submitted"], vocabulary, db.words() if book else ())
        target, mistaken = st.columns(2)
        with target:
            st.markdown("**正确词条**")
            st.write(f"{word['word']} · {word['meaning']}")
            st.caption(word["example"])
        with mistaken:
            st.markdown("**你选的答案对应的词**")
            if matches:
                for match in matches:
                    st.write(f"{match['word']} · {match['meaning']}")
                    st.caption(match["example"])
            else:
                st.caption("当前词库中未找到这个答案对应的英文词。")
        data["误选对应词条"] = [
            {"英文": w["word"], "中文": w["meaning"], "词性": w["pos"], "例句": w["example"]}
            for w in matches[:5]
        ]
        data["目标词例句"] = word["example"]

    if mode in {"出题", "例句"}:
        if not ordered:
            st.info("请先向当前单词书添加词条。")
            return
        by_word = {w["id"]: w for w in ordered}
        choice = st.selectbox("目标单词（待复习薄弱词优先列出）", list(by_word),
                              format_func=lambda i: by_word[i]["word"])
        word = by_word[choice]

    if word:
        data.update(目标词=word["word"], 词义=word["meaning"], 词性=word["pos"])
        memory = by_id.get(word["id"])
        if memory:
            data["单词学习记忆"] = {
                key: memory[key] for key in (
                    "mastery", "correct_count", "wrong_count", "consecutive_correct", "last_review", "next_review"
                )
            }
            st.caption(f"本词掌握度 {memory['mastery']}%，历史错答 {memory['wrong_count']} 次。")
    else:
        summary = db.summary(user, today, book)
        answered = summary["answered"]
        learned = summary["learned"]
        total = len(vocabulary)
        coverage = f"{learned / total:.1%}" if total else "—"
        accuracy = f"{summary['correct'] / answered:.1%}" if answered else "—"
        data = {
            "当前词书累计统计": {
                "累计答题次数": answered,
                "累计答对次数": summary["correct"],
                "总体正确率": accuracy,
            },
            "优先巩固词": [
                {"单词": w["word"], "词义": w["meaning"], "词性": w["pos"],
                 "本词答题次数": w["answered"],
                 "本词答对次数": w["correct"], "本词错答次数": w["wrong"],
                 "本词正确率": f"{w['accuracy']:.1%}"}
                for w in db.weak_answer_stats(user, book)[:3]
            ],
        }

        targets = data["优先巩固词"]

    selection = (user, book, mode, word["id"] if word else None, word.get("token") if word else None,
                 config.local, config.base, config.model)
    key = "ai_study_feedback" if mode == "学习反馈" else "ai_result"
    if mode == "学习反馈":
        selection += (targets,)
    feedback_mode = mode == "学习反馈"
    clicked = st.button("生成", type="primary", disabled=not ready and not feedback_mode)
    saved = st.session_state.get(key)
    if feedback_mode and (clicked or (saved and saved[0] == selection)):
        st.subheader("学习概览")
        st.write(f"当前单词书「{current_book['name']}」")
        st.write(f"已学习 **{learned} 词** · 全书 **{total} 词** · 已学占比 **{coverage}** · 总体正确率 **{accuracy}**")
        if not answered:
            st.info("先在当前单词书完成答题，系统就能根据正确率和错词提供建议。")
            return
        if not targets:
            st.info("当前词书的答题记录全对。可以继续挑战拼写或中译英，检验是否能独立回忆。")
            return
        focus = "、".join(f"{item['单词']}（{item['本词正确率']}）" for item in targets)
        st.write(f"**重点巩固**　{focus}。建议优先复习这些有错答记录的单词。")
        if not ready:
            return

    if clicked:
        st.session_state.pop(key, None)
        try:
            if config.local and mode == "出题":
                pool = [w["word"] for w in vocabulary if w["id"] != word["id"] and w["pos"] == word["pos"]]
                options = random.sample(pool, min(3, len(pool)))
                filler = sorted({w["word"] for w in vocabulary + (db.words() if book else [])
                                 if w["word"] != word["word"] and w["word"] not in options})
                data["干扰选项"] = options + random.sample(filler, 3 - len(options))
                data["参考例句"] = word["example"]
            with st.spinner("正在生成，请稍候…"):
                if mode == "学习反馈":
                    result = validate_feedback(generate(config, mode, data), targets)
                else:
                    raw = generate(config, mode, data)
                    result = validate_question(raw, word["word"]) if mode == "出题" else raw
            st.session_state[key] = (selection, result, uuid4().hex)
        except ModelError as error:
            st.error(str(error))
    saved = st.session_state.get(key)
    if not saved or saved[0] != selection:
        return
    _, result, token = saved
    if mode == "学习反馈":
        for index, item in enumerate(result, start=1):
            st.subheader(f"{index}. {item['单词']}")
            st.write(f"中文释义　{item['词义']}")
            st.write(f"词性　{item['词性']}")
            st.caption(f"正确率 {item['本词正确率']} · 答错 {item['本词错答次数']} / {item['本词答题次数']} 次")
            st.write(f"常见用法　{item['usage']}")
            st.write(f"易混淆点　{item['confusion']}")
            st.write(f"例句　{item['example']}")
            st.write(item["translation"])
        return
    if mode != "出题":
        st.markdown(result)
        return
    result_key = f"ai_answer_{token}"
    submitted = st.session_state.get(result_key)
    with st.form(f"ai_quiz_{token}", enter_to_submit=False):
        choice = st.radio(result["prompt"], result["options"], index=None, disabled=submitted is not None)
        clicked = st.form_submit_button("提交答案", disabled=submitted is not None)
    if clicked:
        if choice is None:
            st.warning("请先选择答案。")
        else:
            db.record(user, word["id"], token, "智能出题", choice, result["answer"], today)
            st.session_state[result_key] = choice
            st.rerun()
    if submitted is not None:
        st.write("你的答案", submitted)
        if submitted == result["answer"]:
            st.success("回答正确 · +1 金币")
        else:
            st.error(f"正确答案是 {result['answer']}。")
        st.write(result["explanation"])

