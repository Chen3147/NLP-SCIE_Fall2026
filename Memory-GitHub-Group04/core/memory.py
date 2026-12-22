from dataclasses import dataclass, replace
from datetime import date, timedelta

MASTERED = 80


@dataclass(frozen=True)
class Memory:
    correct_count: int = 0
    wrong_count: int = 0
    consecutive_correct: int = 0
    mastery: int = 0
    last_review: str | None = None
    next_review: str | None = None


def next_date(mastery: int, today: date) -> str:
    days = (1, 2, 3, 5, 7, 14)[mastery // 20]
    return (today + timedelta(days=days)).isoformat()


def answer(memory: Memory, correct: bool, today: date) -> Memory:
    mastery = max(0, min(100, memory.mastery + (20 if correct else -25)))
    return Memory(
        memory.correct_count + int(correct),
        memory.wrong_count + int(not correct),
        memory.consecutive_correct + 1 if correct else 0,
        mastery,
        today.isoformat(),
        next_date(mastery, today) if correct else today.isoformat(),
    )


def correct_mastery(memory: Memory, mastery: int, today: date) -> Memory:
    if not 0 <= mastery <= 100:
        raise ValueError("掌握度须在 0–100 之间")
    return replace(
        memory,
        mastery=mastery,
        consecutive_correct=0,
        next_review=next_date(mastery, today) if mastery >= MASTERED else today.isoformat(),
    )


def priority(memory: Memory, today: date) -> int:
    overdue = max(0, (today - date.fromisoformat(memory.next_review)).days) if memory.next_review else 0
    age = max(0, (today - date.fromisoformat(memory.last_review)).days) if memory.last_review else 0
    return (100 - memory.mastery + 4 * min(30, overdue) + min(30, age)
            + 5 * min(10, memory.wrong_count) - 3 * min(5, memory.consecutive_correct))


def schedule(words: list[dict], today: date, limit: int) -> list[dict]:
    due = [w for w in words if w["next_review"] is None or w["next_review"] <= today.isoformat()]
    return sorted(due, key=lambda w: (-w["priority"], w["id"]))[:limit]

