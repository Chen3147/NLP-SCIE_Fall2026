from datetime import timedelta

import pandas as pd
import plotly.express as px
import streamlit as st

from core.memory import MASTERED
from views.chicken import sprite_uri


def streak(rows, today):
    days = {row["day"] for row in rows}
    current = today if today.isoformat() in days else today - timedelta(days=1)
    length = 0
    while current.isoformat() in days:
        length += 1
        current -= timedelta(days=1)
    return length


def chart(rows, today):
    history = {row["day"]: row["answered"] for row in rows}
    dates = [today - timedelta(days=offset) for offset in reversed(range(14))]
    frame = pd.DataFrame({"日期": dates, "答题数": [history.get(day.isoformat(), 0) for day in dates]})
    fig = px.bar(frame, x="日期", y="答题数", color_discrete_sequence=["#c85084"])
    fig.update_layout(height=300, margin=dict(t=12, b=8, l=8, r=8))
    fig.update_yaxes(rangemode="tozero")
    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})


def dashboard(db, user, today, book):
    mascot = sprite_uri("chiikawa-home.png")
    st.html(f"""
        <section class="memory-welcome">
            <div>
                <div>英语词汇复习</div>
                <h1>今日学习</h1>
                <p>背单词、做复习，用答题赚到的金币照顾你的吉伊。</p>
            </div>
            <img class="memory-welcome-mascot" src="{mascot}" alt="" width="152" height="152">
        </section>
    """)
    st.subheader(f"「{book['name']}」学习概览")
    summary = db.summary(user, today, book["id"])
    rows = db.checkins(user)
    studied = summary["learned"]
    answered = summary["answered"]
    accuracy = f"{summary['correct'] / answered:.0%}" if answered else "—"
    columns = st.columns(4)
    columns[0].metric("已学习", f"{studied} 词")
    columns[1].metric("已掌握", f"{summary['mastered']} 词")
    columns[2].metric("总体正确率", accuracy, help="当前单词书累计答对次数 ÷ 累计答题次数。")
    columns[3].metric("连续打卡", f"{streak(rows, today)} 天")
    st.subheader("近 14 天答题 · 全部单词书")
    chart(rows, today)
    if not studied:
        st.info("前往「单词学习」开始练习，或先将单词加入复习。")


def checkins(db, user, today):
    st.title("学习打卡")
    st.caption("每次完成词汇答题时自动更新当天记录，按北京时间计算。")
    rows = db.checkins(user)
    today_row = next((r for r in rows if r["day"] == today.isoformat()), None)
    columns = st.columns(3)
    columns[0].metric("今日答题", today_row["answered"] if today_row else 0)
    columns[1].metric("连续打卡", f"{streak(rows, today)} 天")
    columns[2].metric("累计打卡", f"{len(rows)} 天")
    chart(rows, today)
    if rows:
        st.dataframe([{"日期": r["day"], "答题": r["answered"], "正确": r["correct"],
                       "正确率": f"{r['correct'] / r['answered']:.0%}"} for r in reversed(rows)],
                     hide_index=True, use_container_width=True)


def manager(db, user, today, book=0):
    st.title("记忆管理")
    st.caption(f"掌握度达到 {MASTERED} 即计为已掌握。纠错后立即重新安排复习。")
    rows = sorted(db.memories(user, today, book), key=lambda row: (-row["priority"], row["word"]))
    if not rows:
        st.info("开始学习后，单词的记忆记录会显示在这里。")
        return
    st.dataframe([{"单词": w["word"], "正确": w["correct_count"], "错误": w["wrong_count"],
                   "连续正确": w["consecutive_correct"], "掌握度": w["mastery"],
                   "最近复习": w["last_review"], "下次复习": w["next_review"],
                   "优先级": w["priority"]} for w in rows], hide_index=True, use_container_width=True)
    by_id = {w["id"]: w for w in rows}
    word_id = st.selectbox("选择要纠正的单词", list(by_id), format_func=lambda i: by_id[i]["word"])
    word = by_id[word_id]
    with st.form(f"adjust_{user}_{word_id}_{word['mastery']}", enter_to_submit=False):
        mastery = st.slider("掌握度", 0, 100, word["mastery"])
        if st.form_submit_button("保存纠正"):
            db.adjust(user, word_id, mastery, today)
            st.rerun()
    with st.expander("重置单词记忆"):
        st.write("重置会移除此词的掌握度和复习计划，历史答题与打卡记录仍可查看。")
        confirmed = st.checkbox("确认重置该词", key=f"confirm_{user}_{word_id}")
        if st.button("重置", disabled=not confirmed):
            db.reset(user, word_id)
            st.rerun()

