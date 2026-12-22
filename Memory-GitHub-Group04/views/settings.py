import csv

import streamlit as st

from core.database import ROOT, parse_csv
from core.llm import Config, LOCAL_CONFIG, ModelError, test_connection
from core.local_model import MODEL_LABEL, installed


def settings(db, profile, config):
    st.title("系统设置")
    st.subheader("复习设置")
    with st.form(f"schedule_{profile['id']}", enter_to_submit=False):
        size = st.number_input("每轮题量", 1, 50, profile["review_size"])
        if st.form_submit_button("保存题量"):
            db.set_review_size(profile["id"], size)
            st.success("题量已保存，下次开始答题时生效。")

    st.subheader("词库导入")
    st.caption("将表格导入「默认词库」。自建词书可以在「单词书」逐个添加单词。")
    st.download_button("下载示例词库", (ROOT / "data" / "vocabulary.csv").read_bytes(),
                       "vocabulary.csv", mime="text/csv")
    upload = st.file_uploader("上传词库", type=["csv"])
    if st.button("导入词库", disabled=upload is None):
        try:
            words = parse_csv(upload.getvalue())
            inserted = db.import_words(words)
            st.success(f"新增 {inserted} 词，跳过 {len(words) - inserted} 个已有词条。")
        except (UnicodeError, csv.Error):
            st.error("读取词库失败。请下载示例词库，按其格式保存后重新导入。")
        except ValueError as error:
            st.error(f"导入失败：{error}")

    st.subheader("大语言模型")
    active_name = MODEL_LABEL if config.local else "自定义模型服务"
    st.caption(f"当前使用：{active_name}。在这里保存的选择在当前会话内生效。")
    preset = st.radio("模型来源", [MODEL_LABEL, "自定义模型服务"], index=int(not config.local), horizontal=True)
    if preset == MODEL_LABEL:
        ready = installed()
        if ready:
            st.success("本地模型已就绪。可在本机离线生成内容，无需填写服务地址或密钥。")
        else:
            st.warning("本地模型尚未安装，请在项目目录运行「安装本地模型.ps1」。")
        left, right = st.columns(2)
        if left.button("启用本地模型", disabled=not ready or config.local, type="primary"):
            st.session_state["llm_config"] = LOCAL_CONFIG
            st.rerun()
        if right.button("测试本地模型", disabled=not ready):
            show_connection(LOCAL_CONFIG)
    else:
        with st.form("api_settings", enter_to_submit=False):
            base = st.text_input("模型服务地址", value=config.base,
                                 placeholder="填写服务提供方给出的兼容接口基础地址")
            model = st.text_input("模型标识", value=config.model if not config.local else "",
                                  placeholder="填写服务提供方给出的模型标识")
            key = st.text_input("访问密钥", value=config.key, type="password",
                                help="按服务方要求填写。本机自建服务如无密钥可留空。")
            save = st.form_submit_button("保存并启用")
            check = st.form_submit_button("测试连接")
        if save or check:
            if not base.strip() or not model.strip():
                st.warning("请填写模型服务地址和模型标识。")
            else:
                candidate = Config(base.strip(), model.strip(), key.strip())
                if check:
                    show_connection(candidate)
                if save:
                    st.session_state["llm_config"] = candidate
                    st.rerun()


def show_connection(config):
    try:
        with st.spinner("正在测试模型，请稍候…"):
            reply = test_connection(config)
        st.success("模型已成功返回内容。")
        st.write(reply)
    except ModelError as error:
        st.error(str(error))

