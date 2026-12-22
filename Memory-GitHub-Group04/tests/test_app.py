import json

import pytest
from streamlit.testing.v1 import AppTest

import app
from core.database import Database
from core.llm import Config


@pytest.fixture
def page(tmp_path, monkeypatch):
    db = Database(tmp_path / "app.db")
    db.initialize()
    monkeypatch.setattr(app, "open_database", lambda path: db)
    test = AppTest.from_string("from app import main\nmain()", default_timeout=15).run()
    return test, db


def navigate(test, page):
    test.sidebar.radio[0].set_value(page).run()
    assert not test.exception


def press(test, text):
    next(button for button in test.button if button.label == text).click().run()
    assert not test.exception


def test_pages_and_actual_answer_flow(page):
    test, db = page
    assert not test.exception
    navigate(test, "单词学习")
    press(test, "加入复习")
    navigate(test, "智能复习")
    press(test, "开始答题")
    question = next(radio for radio in test.radio if "中文释义" in radio.label)
    memory = db.memories(1, app.study_day())[0]
    question.set_value(next(option for option in question.options if option != memory["meaning"]))
    press(test, "提交答案")
    assert db.memories(1, app.study_day())[0]["wrong_count"] == 1
    assert len(test.error) == 1
    press(test, "查看本轮结果")
    navigate(test, "记忆管理")
    test.slider[0].set_value(87)
    press(test, "保存纠正")
    assert db.memories(1, app.study_day())[0]["mastery"] == 87
    for name in ["学习首页", "学习打卡", "智能学习助手", "对比实验", "系统设置"]:
        navigate(test, name)


def test_custom_book_and_spelling_round(page):
    test, db = page
    navigate(test, "单词书")
    next(w for w in test.text_input if w.label == "单词书名称").set_value("我的词书")
    press(test, "新建单词书")
    for label, value in [("英文单词", "reliable"), ("词性", "形容词"), ("中文释义", "可靠的")]:
        next(w for w in test.text_input if w.label == label).set_value(value)
    test.text_area[0].set_value("She is reliable.")
    press(test, "添加到当前单词书")
    book = db.books(1)[-1]["id"]
    assert test.sidebar.selectbox[1].value == book
    navigate(test, "单词学习")
    for kind, answer in [("看英文选中文", "可靠的"), ("看中文选英文", "reliable"), ("拼写测试", " RELIABLE ")]:
        next(radio for radio in test.radio if radio.label == "练习题型").set_value(kind).run()
        press(test, "开始答题")
        if kind == "拼写测试":
            next(w for w in test.text_input if "拼写英文" in w.label).set_value(answer)
        else:
            next(radio for radio in test.radio if answer in radio.options).set_value(answer)
        press(test, "提交答案")
        assert any("回答正确" in alert.value for alert in test.success)
        press(test, "查看本轮结果")
    assert db.coins(1) == 3
    assert db.memories(1, app.study_day(), book)[0]["mastery"] == 60
    navigate(test, "养吉伊")
    press(test, "免费领养吉伊")
    assert db.chicken(1, app.study_day())["alive"]
    navigate(test, "单词书")
    test.checkbox[0].check().run()
    press(test, "删除单词书")
    assert len(db.books(1)) == 1
    assert db.coins(1) == 3


def test_all_preset_books_import_into_independent_books(page):
    test, db = page
    navigate(test, "单词书")
    for name in ("四级词汇", "六级词汇", "通信专业科技英语"):
        test.button(key=f"import_{name}").click().run()
        assert not test.exception
        book = db.books(1)[-1]
        assert book["name"] == name and book["word_count"] == 100
        assert test.sidebar.selectbox[1].value == book["id"]
    test.button(key="import_四级词汇").click().run()
    assert any("已有同名单词书" in alert.value for alert in test.error)
    assert len(db.books(1)) == 4
    assert len(db.words()) >= 72


def test_experiment_complete_without_changing_memory(page):
    test, db = page
    navigate(test, "对比实验")
    press(test, "开始前测")
    state_key = "experiment_v2_1_0"
    for index in range(10):
        q = next(r for r in test.radio if "中文释义" in r.label)
        answer = test.session_state[state_key]["questions"][index]["answer"]
        q.set_value(next(choice for choice in q.options if choice != answer) if index < 3 else answer).run()
        messages = test.error if index < 3 else test.success
        assert any(("答错了" if index < 3 else "答对了") in message.value for message in messages)
        press(test, "下一题" if index < 9 else "查看背诵词表")
    branches = test.session_state[state_key]["branches"]
    assert [len(branch["words"]) for branch in branches.values()] == [10, 10]
    for mode in ("有记忆", "无记忆"):
        press(test, f"开始{mode}测试")
        for _ in range(9):
            press(test, "下一张")
        press(test, "开始后测")
        for index in range(10):
            q = next(r for r in test.radio if "中文释义" in r.label)
            answer = test.session_state[state_key]["branches"][mode]["questions"][index]["answer"]
            q.set_value(next(choice for choice in q.options if choice != answer) if index == 0 else answer).run()
            messages = test.error if index == 0 else test.success
            assert any(("答错了" if index == 0 else "答对了") in message.value for message in messages)
            press(test, "下一题" if index < 9 else "查看后测结果")
        assert test.session_state[state_key]["branches"][mode]["phase"] == "done"
    assert len(test.get("download_button")) == 2
    assert len(db.experiment_seen_words(1, 0)) == 27
    assert not db.memories(1, app.study_day())
    assert db.coins(1) == 0


def test_mistake_shows_wrong_chinese_choice_english_word(page, monkeypatch):
    test, db = page
    words = {word["word"]: word for word in db.words()}
    target, distraction = words["access"], words["progress"]
    db.record(1, target["id"], "access_mistake", "学习", distraction["meaning"], target["meaning"], app.study_day())
    test.session_state["llm_config"] = Config("https://example.test/v1", "test", "")
    navigate(test, "智能学习助手")
    next(radio for radio in test.radio if radio.label == "学习任务").set_value("错题讲解").run()
    assert any("progress" in item.value and "进步" in item.value for item in test.markdown)

    def generate(config, task, data):
        assert task == "错题讲解"
        assert data["误选对应词条"][0]["英文"] == "progress"
        assert target["example"] == data["目标词例句"]
        return "access 表示使用权限，progress 表示进展。"

    monkeypatch.setattr("views.assistant.generate", generate)
    press(test, "生成")
    assert any("access 表示" in item.value for item in test.markdown)


def test_generated_question_updates_persistent_memory(page, monkeypatch):
    test, db = page
    calls = []

    def generate(config, task, data):
        calls.append(data)
        return ('{"prompt":"They will ____ the plan.","options":["abandon","evidence",'
                '"library","priority"],"answer":"abandon","explanation":"abandon 意为放弃。"}')

    monkeypatch.setattr("views.assistant.generate", generate)
    word = db.words()[0]
    db.learn(1, word["id"])
    test.session_state["llm_config"] = Config("https://example.test/v1", "test", "")
    navigate(test, "智能学习助手")
    press(test, "生成")
    assert calls[0]["单词学习记忆"]["mastery"] == 0
    q = next(r for r in test.radio if "____" in r.label)
    q.set_value("abandon")
    press(test, "提交答案")
    assert db.memories(1, app.study_day())[0]["mastery"] == 20



def test_dashboard_and_feedback_use_answer_history(page, monkeypatch):
    test, db = page
    assert next(m for m in test.metric if m.label == "总体正确率").value == "—"
    words = {word["word"]: word["id"] for word in db.words()}
    today = app.study_day()
    db.learn(1, words["adequate"])
    db.add_profile("另一个档案")
    db.record(2, words["adequate"], "other_user", "学习", "错误", "正确", today)
    book = db.add_book(1, "另一本词书")
    db.add_book_word(1, book, "other", "其他", "adj.", "Try the other door.")
    db.record(1, db.words(book)[0]["id"], "other_book", "学习", "错误", "正确", today)
    attempts = {
        "access": [False, False],
        "reduce": [False],
        "academic": [False, True],
        "compare": [True, True],
    }
    for word, results in attempts.items():
        for index, correct in enumerate(results):
            db.record(1, words[word], f"{word}-{index}", "学习",
                      "正确" if correct else "错误", "正确", today)
    db.reset(1, words["access"])
    test.run()
    assert next(m for m in test.metric if m.label == "总体正确率").value == "43%"

    def generate(config, task, data):
        assert task == "学习反馈"
        assert data["当前词书累计统计"]["总体正确率"] == "42.9%"
        weak = data["优先巩固词"]
        assert [word["单词"] for word in weak] == ["access", "reduce", "academic"]
        assert weak[0]["本词错答次数"] == 2
        assert weak[2]["本词正确率"] == "50.0%"
        assert "掌握" not in str(data)
        assert weak[1]["词性"] == "v."

        return json.dumps({"entries": [
            {"word": word["单词"], "usage": "说明常见搭配", "confusion": "区分近义表达",
             "example": f"We practice the word {word['单词']}.", "translation": "句子译文"}
            for word in reversed(weak)
        ]})

    monkeypatch.setattr("views.assistant.generate", generate)
    test.session_state["llm_config"] = Config("https://example.test/v1", "test", "")
    navigate(test, "智能学习助手")
    next(r for r in test.radio if r.label == "学习任务").set_value("学习反馈").run()
    assert not test.subheader
    assert not any("重点巩固" in item.value for item in test.markdown)
    press(test, "生成")
    assert [item.value for item in test.subheader] == ["学习概览", "1. access", "2. reduce", "3. academic"]
    lines = [item.value for item in test.markdown]
    assert "当前单词书「默认词库」" in lines
    assert f"已学习 **4 词** · 全书 **{len(words)} 词** · 已学占比 **{4 / len(words):.1%}** · 总体正确率 **42.9%**" in lines
    assert any("access（0.0%）、reduce（0.0%）、academic（50.0%）" in line for line in lines)
    assert "中文释义　减少；降低" in lines
    assert lines.index("词性　v.") < lines.index("例句　We practice the word reduce.")
    assert "常见用法　说明常见搭配" in lines
    assert "易混淆点　区分近义表达" in lines

    monkeypatch.setattr("views.assistant.generate", lambda *_: '{"entries":[{"word":"invented"}]}')
    press(test, "生成")
    assert any("逐词讲解不完整" in item.value for item in test.error)
    assert [item.value for item in test.subheader] == ["学习概览"]
