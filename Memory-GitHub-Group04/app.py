import streamlit as st
from dotenv import load_dotenv

from core.database import ROOT, Database, study_day
from core.llm import default_config
from views.assistant import assistant
from views.books import book_manager
from views.chicken import chicken, sprite_uri
from views.chinese_ui import install
from views.experiment import experiment
from views.progress import checkins, dashboard, manager
from views.settings import settings
from views.study import learning, review


@st.cache_resource
def open_database(path):
    db = Database(path)
    db.initialize()
    return db


def main():
    st.set_page_config(page_title="词汇记忆 · 英语复习", page_icon="📚", layout="wide",
                       menu_items={"Get help": None, "Report a bug": None, "About": None})
    install()
    st.html(ROOT / "views" / "style.css")
    nav_art = sprite_uri("chiikawa-navigation.jpg")
    st.html(f'<style>:root {{ --feature-icon-image: url("{nav_art}"); }}</style>')
    load_dotenv(ROOT / ".env")
    db = open_database(ROOT / "data" / "memory.db")
    today = study_day()
    profiles = {row["id"]: row for row in db.profiles()}
    with st.sidebar:
        st.header("英语词汇复习")
        user = st.selectbox("学习档案", list(profiles), format_func=lambda i: profiles[i]["name"])
        books = {row["id"]: row for row in db.books(user)}
        book_key = f"active_book_{user}"
        if st.session_state.get(book_key) not in books:
            st.session_state[book_key] = 0
        pending = st.session_state.pop(f"next_book_{user}", None)
        if pending in books:
            st.session_state[book_key] = pending
        book = st.selectbox("当前单词书", list(books), format_func=lambda i: books[i]["name"], key=book_key)
        st.caption(f"{books[book]['word_count']} 个词　·　🪙 {db.coins(user)} 金币")
        page = st.radio("功能", [
            "学习首页", "单词学习", "智能复习", "智能学习助手",
            "单词书", "养吉伊", "记忆管理", "学习打卡", "对比实验", "系统设置",
        ], key="feature_navigation")
        with st.expander("新建本地档案"):
            with st.form("profile", enter_to_submit=False):
                name = st.text_input("档案名称")
                if st.form_submit_button("新建"):
                    try:
                        db.add_profile(name)
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        st.rerun()
    profile = profiles[user]
    config = st.session_state.get("llm_config") or default_config()
    match page:
        case "学习首页":
            dashboard(db, user, today, books[book])
        case "单词学习":
            learning(db, profile, db.words(book), today, book)
        case "智能复习":
            review(db, profile, db.words(book), today, book)
        case "智能学习助手":
            assistant(db, profile, db.words(book), today, config, books[book])
        case "单词书":
            book_manager(db, user, books[book])
        case "养吉伊":
            chicken(db, user, today)
        case "记忆管理":
            manager(db, user, today, book)
        case "学习打卡":
            checkins(db, user, today)
        case "对比实验":
            experiment(db, db.words(book), user, book, books[book]["name"])
        case "系统设置":
            settings(db, profile, config)


if __name__ == "__main__":
    main()

