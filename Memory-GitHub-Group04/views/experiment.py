import random

import pandas as pd
import streamlit as st

from core.experiment import MODES, PRETEST_SIZE, WITH_MEMORY, WITHOUT_MEMORY, assign, pretest_words
from core.quiz import make_question
from views.study import card


def experiment(db, vocabulary, user, book=0, book_name="默认词库"):
    st.title("有记忆与无记忆对比")
    st.caption(f"实验词库为「{book_name}」，共 {len(vocabulary)} 个词。")
    if len(vocabulary) < PRETEST_SIZE:
        st.info("前测需要 10 个单词。请给当前书补充词条，或切换单词书。")
        return
    key = f"experiment_v2_{user}_{book}"
    state = st.session_state.get(key)
    if state is None:
        st.write("先答 10 道前测题，再查看两种模式本轮的背诵词表。")
        seed = st.number_input("随机种子", min_value=0, max_value=999999, value=42)
        if st.button("开始前测", type="primary"):
            seen = db.experiment_seen_words(user, book)
            selected = pretest_words(vocabulary, seen, seed)
            st.session_state[key] = {
                "phase": "pre", "seed": seed, "pretest": [], "index": 0,
                "questions": [make_question(w, vocabulary, random.Random(seed + i))
                              for i, w in enumerate(selected)],
            }
            st.rerun()
        return
    if state["phase"] == "pre":
        pretest(db, state, user)
        return

    mode = state.get("active")
    if mode:
        study_mode(db, state, user, mode)
        return
    overview(db, state, vocabulary, key, user, book)


def feedback_question(state, question, total, advance, last_label, on_answer=None):
    index = state["index"]
    word = question["word"]
    radio_key = f"experiment_answer_{question['token']}"

    def grade():
        state["selected"] = st.session_state[radio_key]
        if on_answer:
            on_answer()

    def move_on():
        advance(state.pop("selected") == question["answer"])

    st.progress(index / total, text=f"第 {index + 1} / {total} 题")
    selected = state.get("selected")
    st.radio(question["prompt"], question["options"], index=None, key=radio_key,
             on_change=grade, disabled=selected is not None)
    if selected is None:
        st.caption("选择后立即显示结果。")
        return
    if selected == question["answer"]:
        st.success(f"答对了。{word['word']} 的中文释义是「{question['answer']}」。")
    else:
        st.error(f"答错了。{word['word']} 的正确释义是「{question['answer']}」。")
    st.button(last_label if index + 1 == total else "下一题", on_click=move_on, type="primary")


def pretest(db, state, user):
    st.subheader("十词前测")
    question = state["questions"][state["index"]]
    word = question["word"]

    def advance(passed):
        state["pretest"].append((word, passed))
        state["index"] += 1
        if state["index"] == PRETEST_SIZE:
            state["phase"] = "ready"

    feedback_question(state, question, PRETEST_SIZE, advance, "查看背诵词表",
                      on_answer=lambda: db.mark_experiment_seen(user, word["id"]))


def overview(db, state, vocabulary, key, user, book):
    right_count = sum(correct for _, correct in state["pretest"])
    st.success(f"前测完成 · 答对 {right_count} / {PRETEST_SIZE} 题")
    if "branches" not in state:
        seen = db.experiment_seen_words(user, book)
        lists = assign(state["pretest"], vocabulary, seen, state["seed"])
        shortage = sum(PRETEST_SIZE - len(words) for words in lists.values())
        if shortage:
            st.warning(f"要生成两张各 10 个词、互不重复的词表，当前还缺 {shortage} 个新词。"
                       "可以给当前词书添加词条，再回到此页。前测结果会保留。")
        else:
            state["branches"] = {mode: {"words": words, "phase": "cards", "index": 0, "post": []}
                                 for mode, words in lists.items()}
    if "branches" in state:
        st.subheader("本轮背诵词表")
        st.caption("有记忆优先复习前测错词，再用新词补齐。无记忆全部背新词。")
        mistakes = {word["id"] for word, correct in state["pretest"] if not correct}
        for column, mode in zip(st.columns(2), MODES):
            with column:
                st.markdown(f"**{mode} · {PRETEST_SIZE} 词**")
                st.dataframe([
                    {"单词": word["word"], "选词依据": "前测错词" if word["id"] in mistakes else "未背过"}
                    for word in state["branches"][mode]["words"]
                ], height=389, hide_index=True, use_container_width=True)
        for column, mode in zip(st.columns(2, vertical_alignment="center"), MODES):
            with column:
                show_start(state, vocabulary, mode, state["branches"][mode])
        if any(branch["phase"] == "done" for branch in state["branches"].values()):
            results(state)
    if st.button("重新开始前测"):
        st.session_state.pop(key, None)
        st.rerun()


def show_start(state, vocabulary, mode, branch):
    button_area = st
    if mode == WITH_MEMORY:
        icon, button_area = st.columns([1, 5], vertical_alignment="center")
        icon.html('<span class="memory-experiment-mascot" aria-hidden="true"></span>')
    if branch["phase"] == "done":
        button_area.success("已完成")
    elif button_area.button(f"开始{mode}测试", disabled=not branch["words"], key=f"begin_{mode}",
                            type="primary" if mode == WITH_MEMORY else "secondary"):
        rng = random.Random(state["seed"] + 1 + MODES.index(mode))
        branch["questions"] = [make_question(word, vocabulary, rng) for word in branch["words"]]
        state["active"] = mode
        st.rerun()


def study_mode(db, state, user, mode):
    branch = state["branches"][mode]
    words = branch["words"]
    index = branch["index"]
    st.subheader(f"{mode} · {'背诵' if branch['phase'] == 'cards' else '后测'}")
    if branch["phase"] == "cards":
        st.caption(f"背诵卡片 {index + 1} / {len(words)}")
        db.mark_experiment_seen(user, words[index]["id"])
        card(words[index])
        if st.button("下一张" if index + 1 < len(words) else "开始后测", type="primary"):
            branch["index"] += 1
            if branch["index"] == len(words):
                branch.update(phase="post", index=0)
            st.rerun()
        return
    def advance(passed):
        branch["post"].append(passed)
        branch["index"] += 1
        if branch["index"] == len(words):
            branch["phase"] = "done"
            state.pop("active")

    feedback_question(branch, branch["questions"][index], len(words), advance, "查看后测结果")


def results(state):
    summary, detail = [], []
    pretest_by_id = {word["id"]: passed for word, passed in state["pretest"]}
    for mode in MODES:
        branch = state["branches"][mode]
        if branch["phase"] != "done":
            continue
        words, post = branch["words"], branch["post"]
        summary.append({"模式": mode, "背诵词数": len(words), "后测答对": sum(post),
                        "后测正确率": f"{sum(post) / len(words):.0%}"})
        detail.extend({
            "模式": mode, "单词": word["word"],
            "前测": "答错" if word["id"] in pretest_by_id else "未参加前测",
            "后测": "答对" if passed else "答错", "随机种子": state["seed"],
        } for word, passed in zip(words, post))
    st.subheader("实验结果")
    st.dataframe(summary, hide_index=True, use_container_width=True)
    st.caption("两组词的起点不同。后测成绩分别反映错词纠正与新词学习，适合展示两种选词方式的差异。")
    for label, rows, filename in (
        ("下载逐词数据", detail, "experiment_detail.csv"),
        ("下载汇总指标", summary, "experiment_summary.csv"),
    ):
        st.download_button(label, pd.DataFrame(rows).to_csv(index=False).encode("utf-8-sig"),
                           filename, mime="text/csv")

