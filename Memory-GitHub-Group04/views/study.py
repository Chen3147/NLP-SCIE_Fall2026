import random

import streamlit as st

from core.memory import schedule
from core.quiz import PRACTICE_TYPES, SPELLING, make_question


def card(word):
    with st.container(border=True):
        st.subheader(word["word"])
        st.caption(word["pos"])
        st.write(word["meaning"])
        st.write(word["example"])


def quiz_in_progress(key):
    state = st.session_state.get(key)
    return state and state["index"] < len(state["questions"])


def quiz_button(db, user, vocabulary, words, today, mode, key, fallback=()):
    if not quiz_in_progress(key):
        type_key = f"type_{key}"
        st.radio("练习题型", PRACTICE_TYPES, horizontal=True, key=type_key)

        def begin():
            kind = st.session_state[type_key]
            st.session_state[key] = {
                "questions": [make_question(w, vocabulary, kind=kind, fallback=fallback) for w in words],
                "index": 0, "score": 0,
            }

        st.button("开始答题", key=f"start_{key}", type="primary", disabled=not words, on_click=begin)
    state = st.session_state.get(key)
    if not state:
        return
    index = state["index"]
    questions = state["questions"]
    if index == len(questions):
        st.success(f"本轮完成 · 答对 {state['score']} / {len(questions)} 题 · 获得 {state['score']} 金币")
        return

    question = questions[index]
    token = question["token"]
    st.progress(index / len(questions), text=f"{question['kind']} · 第 {index + 1} / {len(questions)} 题")
    already = "correct" in state
    with st.form(f"quiz_{token}", enter_to_submit=False):
        if question["kind"] == SPELLING:
            choice = st.text_input(question["prompt"], disabled=already, autocomplete="off")
            choice = choice.strip().casefold()
        else:
            choice = st.radio(question["prompt"], question["options"], index=None, disabled=already)
        submit = st.form_submit_button("提交答案", disabled=already, type="primary")
    if submit:
        if not choice:
            st.warning("请先作答。")
        else:
            try:
                state["correct"] = db.record(
                    user, question["word"]["id"], token, f"{mode}·{question['kind']}",
                    choice, question["answer"], today,
                )
            except ValueError as error:
                st.session_state.pop(key, None)
                st.error(str(error))
                return
            state["score"] += int(state["correct"])
            st.rerun()
    if already:
        if state["correct"]:
            st.success("回答正确 · +1 金币")
        else:
            st.error(f"正确答案是 {question['answer']}。")
        st.write(question["word"]["example"])

        def advance():
            state.pop("correct")
            state["index"] += 1

        label = "下一题" if index + 1 < len(questions) else "查看本轮结果"
        st.button(label, key=f"next_{token}", on_click=advance)
    st.button("结束本轮", key=f"stop_{key}", on_click=st.session_state.pop, args=(key, None))


def learning(db, profile, vocabulary, today, book=0):
    st.title("单词学习")
    user = profile["id"]
    key = f"learn_quiz_{user}_{book}"
    matches = []
    if not quiz_in_progress(key):
        if not vocabulary:
            st.info("这本单词书还没有词条。打开「单词书」添加第一个词。")
            return
        query = st.text_input("搜索英文单词或中文释义")
        matches = [w for w in vocabulary if query.strip().casefold() in (w["word"] + w["meaning"]).casefold()]
        if matches:
            by_id = {w["id"]: w for w in matches}
            selected = st.selectbox("词汇", list(by_id), format_func=lambda word_id: by_id[word_id]["word"])
            word = by_id[selected]
            card(word)
            if st.button("加入复习", key=f"learn_{word['id']}"):
                db.learn(user, word["id"])
                st.toast("已加入当前单词书的复习计划。")
        else:
            st.info("没有匹配的词条。")
        st.divider()
        st.subheader("词汇练习")
    size = min(len(matches), profile["review_size"])
    quiz_button(db, user, vocabulary, random.sample(matches, size), today, "学习", key,
                db.words() if book else ())


def review(db, profile, vocabulary, today, book=0):
    st.title("智能复习")
    user = profile["id"]
    key = f"review_quiz_{user}_{book}"
    words = []
    if not quiz_in_progress(key):
        memories = db.memories(user, today, book)
        words = schedule(memories, today, profile["review_size"])
        st.write(f"当前单词书安排 {len(words)} 个待复习词。")
        if words:
            with st.expander("查看本轮复习顺序"):
                st.table([{"单词": w["word"], "掌握度": w["mastery"], "优先级": w["priority"]} for w in words])
        else:
            st.info("今天的队列为空。可在「单词学习」中加入词汇，或查看「记忆管理」中的下次复习日期。")
    quiz_button(db, user, vocabulary, words, today, "复习", key, db.words() if book else ())

