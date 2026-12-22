import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest

from core import llm
from core.database import Database, parse_csv
from core.experiment import WITH_MEMORY, WITHOUT_MEMORY, assign, pretest_words
from core.memory import Memory, answer, correct_mastery, priority, schedule
from core.quiz import make_question

TODAY = date(2026, 12, 9)


@pytest.fixture
def db(tmp_path):
    result = Database(tmp_path / "test.db")
    result.initialize()
    return result


def test_initialization_and_restart(db):
    words = db.words()
    assert len(words) >= 50
    word = words[0]["id"]
    db.record(1, word, "attempt", "学习", "correct", "correct", TODAY)
    restarted = Database(db.path)
    restarted.initialize()
    assert restarted.words() == words
    assert restarted.memories(1, TODAY)[0]["mastery"] == 20
    assert restarted.checkins(1) == [{"day": TODAY.isoformat(), "answered": 1, "correct": 1}]


def test_idempotency_concurrent(db):
    word = db.words()[0]["id"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: db.record(1, word, "same", "复习", "wrong", "right", TODAY), range(12)))
    assert db.memories(1, TODAY)[0]["wrong_count"] == 1
    assert db.checkins(1)[0]["answered"] == 1
    assert db.mistakes(1)[0]["submitted"] == "wrong"


def test_correction_reset_and_profiles(db):
    word = db.words()[0]["id"]
    db.add_profile("其他用户")
    db.record(1, word, "a", "学习", "yes", "yes", TODAY)
    db.adjust(1, word, 90, TODAY)
    assert db.memories(1, TODAY)[0]["next_review"] > TODAY.isoformat()
    db.adjust(1, word, 15, TODAY)
    assert db.memories(1, TODAY)[0]["next_review"] == TODAY.isoformat()
    assert not db.memories(2, TODAY)
    db.reset(1, word)
    assert not db.memories(1, TODAY)
    assert db.checkins(1)[0]["answered"] == 1


def test_csv_import_preserves_existing_words(db):
    content = "word,meaning,pos,example\nAbandon,放弃,v.,Example\nrarely,很少,adv.,I rarely take taxis.\n"
    rows = parse_csv(content.encode("utf-8-sig"))
    assert db.import_words(rows) == 1
    assert db.import_words(rows) == 0
    with pytest.raises(ValueError):
        parse_csv(b"foo,bar\n1,2")


def test_memory_bounds_and_spacing():
    learned = Memory()
    assert answer(learned, False, TODAY).mastery == 0
    for _ in range(6):
        learned = answer(learned, True, TODAY)
    assert learned.mastery == 100
    assert learned.consecutive_correct == 6
    assert learned.next_review == (TODAY + timedelta(days=14)).isoformat()
    wrong = answer(learned, False, TODAY)
    assert wrong.mastery == 75 and wrong.consecutive_correct == 0
    assert wrong.next_review == TODAY.isoformat()
    assert priority(wrong, TODAY + timedelta(days=5)) > priority(wrong, TODAY)
    with pytest.raises(ValueError):
        correct_mastery(wrong, 101, TODAY)


def test_due_weak_words_have_priority(db):
    weak, unknown, strong = db.words()[:3]
    db.record(1, weak["id"], "wrong", "学习", "bad", "good", TODAY)
    db.learn(1, unknown["id"])
    db.adjust(1, strong["id"], 90, TODAY)
    selected = schedule(db.memories(1, TODAY), TODAY, 10)
    assert [word["id"] for word in selected] == [weak["id"], unknown["id"]]


def test_question_has_distinct_options(db):
    words = db.words()
    question = make_question(words[0], words)
    assert len(set(question["options"])) == 4
    assert question["answer"] == words[0]["meaning"]


def test_experiment_uses_mistakes_and_only_unseen_words(db):
    vocabulary = db.words()[:35]
    learned = vocabulary[11]["id"]
    exposed = vocabulary[12]["id"]
    db.record(1, learned, "history", "学习", "wrong", "right", TODAY)
    db.reset(1, learned)
    db.mark_experiment_seen(1, exposed)
    seen = db.experiment_seen_words(1, 0)
    assert seen == {learned, exposed}
    sample = pretest_words(vocabulary, seen, seed=0)
    assert len(sample) == 10 and seen <= {word["id"] for word in sample}
    pre = [(word, i >= 3) for i, word in enumerate(vocabulary[:10])]
    result = assign(pre, vocabulary, seen, seed=0)
    assert result[WITH_MEMORY][:3] == vocabulary[:3]
    assert all(len(words) == 10 for words in result.values())
    known = seen | {word["id"] for word, _ in pre}
    baseline = {word["id"] for word in result[WITHOUT_MEMORY]}
    adaptive = {word["id"] for word in result[WITH_MEMORY]}
    assert not baseline & (known | adaptive)
    assert not {word["id"] for word in result[WITH_MEMORY][3:]} & known
    assert all(len(words) == 10 for words in assign([(word, True) for word, _ in pre], vocabulary, seen, 0).values())
    assert not assign(pre, vocabulary[:10], seen, seed=0)[WITHOUT_MEMORY]


def test_model_prompt_and_question_contract(monkeypatch):
    payload = {"目标词": "adjust", "单词学习记忆": {"mastery": 20}}
    result = {"prompt": "Please ____ the seat.", "options": ["adjust", "hide", "build", "find"],
              "answer": "adjust", "explanation": "adjust 表示调整。"}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit):
            return json.dumps({"choices": [{"message": {"content": json.dumps(result)}}]}).encode()

    class Opener:
        def open(self, request, timeout):
            assert request.full_url == "https://example.test/v1/chat/completions"
            assert request.get_header("Authorization") == "Bearer test-key"
            body = json.loads(request.data)
            assert body["model"] == "test-model"
            assert json.loads(body["messages"][1]["content"]) == payload
            return Response()

    monkeypatch.setattr(llm, "build_opener", lambda handler: Opener())
    raw = llm.generate(llm.Config("https://example.test/v1", "test-model", "test-key"), "出题", payload)
    assert llm.validate_question(raw, "adjust") == result
    with pytest.raises(llm.ModelError):
        llm.validate_question(raw, "abandon")
    with pytest.raises(llm.ModelError):
        llm.generate(llm.Config("http://example.test/v1", "test-model", ""), "出题", payload)

