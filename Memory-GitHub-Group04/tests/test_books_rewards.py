from datetime import date, timedelta

import pytest

from core.database import Database
from core.quiz import CHINESE_TO_ENGLISH, SPELLING, make_question

TODAY = date(2026, 12, 11)


def test_same_word_in_separate_books_can_be_practiced_and_deleted(tmp_path):
    db = Database(tmp_path / "books.db")
    db.initialize()
    first = db.add_book(1, "生词")
    second = db.add_book(1, "复习")
    for book in (first, second):
        db.add_book_word(1, book, "Reliable", "可靠的", "形容词", "She is reliable.")
    left, right = db.words(first)[0], db.words(second)[0]
    assert left["id"] != right["id"]
    for kind in (CHINESE_TO_ENGLISH, SPELLING):
        question = make_question(left, [left], kind=kind, fallback=db.words())
        assert question["answer"] == "reliable"
        assert len(question["options"]) == (4 if kind == CHINESE_TO_ENGLISH else 0)

    db.record(1, left["id"], "left", "学习", "reliable", "reliable", TODAY)
    db.record(1, right["id"], "right", "学习", "wrong", "reliable", TODAY)
    assert db.memories(1, TODAY, first)[0]["mastery"] == 20
    assert db.memories(1, TODAY, second)[0]["mastery"] == 0
    db.delete_book(1, first)
    assert not db.words(first)
    assert db.words(second) == [right]
    assert db.memories(1, TODAY, second)[0]["wrong_count"] == 1
    assert db.coins(1) == 1
    with pytest.raises(ValueError):
        db.record(1, left["id"], "stale", "学习", "reliable", "reliable", TODAY)
    with pytest.raises(ValueError):
        db.delete_book(1, 0)


def test_reward_is_idempotent_and_chicken_grows_and_can_starve(tmp_path):
    db = Database(tmp_path / "rewards.db")
    db.initialize()
    word = db.words()[0]["id"]
    db.adopt_chicken(1, TODAY)
    assert db.chicken(1, TODAY)["stage"] == "婴儿吉伊"
    with pytest.raises(ValueError):
        db.feed_chicken(1, TODAY)

    for token in range(30):
        for _ in range(2):
            db.record(1, word, str(token), "学习", "correct", "correct", TODAY)
    assert db.coins(1) == 30
    feeding_day = TODAY + timedelta(days=1)
    for _ in range(3):
        db.feed_chicken(1, feeding_day)
    assert db.chicken(1, feeding_day)["stage"] == "抱抱小鸭"
    for _ in range(3):
        db.feed_chicken(1, feeding_day)
    assert db.chicken(1, feeding_day)["stage"] == "读书吉伊"
    assert db.coins(1) == 0
    for token in range(30, 45):
        db.record(1, word, str(token), "学习", "correct", "correct", feeding_day)
    for _ in range(3):
        db.feed_chicken(1, feeding_day)
    assert db.chicken(1, feeding_day)["stage"] == "探险吉伊"
    assert db.chicken(1, TODAY + timedelta(days=3))["alive"]
    expired = TODAY + timedelta(days=4)
    assert not db.chicken(1, expired)["alive"]
    db.adopt_chicken(1, expired)
    assert db.chicken(1, expired)["feedings"] == 0

