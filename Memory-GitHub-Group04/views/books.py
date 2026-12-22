import csv

import streamlit as st

from core.database import ROOT, parse_csv

PRESET_BOOKS = ("四级词汇", "六级词汇", "通信专业科技英语")


def book_manager(db, user, current):
    st.title("单词书")
    st.caption("从左侧切换单词书。同一个单词在不同书里分别记录掌握度和复习日期。")
    with st.expander("新建单词书", expanded=current["id"] == 0):
        with st.form(f"create_book_{user}", clear_on_submit=True, enter_to_submit=False):
            name = st.text_input("单词书名称", max_chars=40, placeholder="例如：本周错词")
            if st.form_submit_button("新建单词书", type="primary"):
                try:
                    book = db.add_book(user, name)
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.session_state[f"next_book_{user}"] = book
                    st.rerun()

    message = st.session_state.pop(f"book_import_message_{user}", None)
    if message:
        st.success(message)
    with st.expander("精选词书 · 一键导入", expanded=current["id"] == 0):
        st.caption("每本含 100 个词条、中文释义、词性和英文例句。")
        for name in PRESET_BOOKS:
            content = (ROOT / "data" / "wordbooks" / f"{name}.csv").read_bytes()
            title, action, download = st.columns([2, 1, 1])
            title.write(name)
            if action.button("导入为新书", key=f"import_{name}"):
                try:
                    imported, count = db.import_book(user, name, parse_csv(content))
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.session_state[f"next_book_{user}"] = imported
                    st.session_state[f"book_import_message_{user}"] = f"已导入「{name}」，共 {count} 个词。"
                    st.rerun()
            download.download_button("下载文件", content, file_name=f"{name}.csv",
                                     mime="text/csv", key=f"download_{name}")

    book = current["id"]
    st.subheader(current["name"])
    words = db.words(book)
    if words:
        st.dataframe([{"单词": w["word"], "中文释义": w["meaning"], "词性": w["pos"], "例句": w["example"]}
                      for w in words], hide_index=True, use_container_width=True)
    else:
        st.info("这本书还没有词条。可以在下方添加。")
    if book == 0:
        return

    with st.expander("添加单词", expanded=not words):
        with st.form(f"add_word_{book}", clear_on_submit=True, enter_to_submit=False):
            left, right = st.columns([2, 1])
            word = left.text_input("英文单词", max_chars=100, placeholder="例如：reliable")
            pos = right.text_input("词性", max_chars=40, placeholder="例如：形容词")
            meaning = st.text_input("中文释义", max_chars=500)
            example = st.text_area("英文例句", max_chars=500)
            if st.form_submit_button("添加到当前单词书", type="primary"):
                try:
                    db.add_book_word(user, book, word, meaning, pos, example)
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.rerun()

    with st.expander("批量导入到当前单词书"):
        st.caption("上传包含 word、meaning、pos、example 四列的 UTF-8 CSV。书内已有词条会跳过。")
        uploaded = st.file_uploader("上传词书 CSV", type=["csv"], key=f"book_csv_{book}")
        if st.button("导入到当前单词书", disabled=uploaded is None, key=f"bulk_words_{book}"):
            try:
                rows = parse_csv(uploaded.getvalue())
                count = db.import_words(rows, book, user=user)
            except (ValueError, csv.Error) as error:
                st.error(f"导入失败：{error}")
            else:
                st.session_state[f"book_import_message_{user}"] = f"新增 {count} 个词，跳过 {len(rows) - count} 个词。"
                st.rerun()

    with st.expander("删除整本单词书"):
        st.warning(f"删除「{current['name']}」会清除这本书的词条、词汇记忆和错题记录。")
        confirmed = st.checkbox("确认删除这本单词书及其中的记录", key=f"delete_confirm_{book}")
        if st.button("删除单词书", disabled=not confirmed, key=f"delete_book_{book}"):
            try:
                db.delete_book(user, book)
            except ValueError as error:
                st.error(str(error))
            else:
                st.session_state[f"next_book_{user}"] = 0
                st.rerun()

