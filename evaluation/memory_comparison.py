"""A fixed learner vs. two schedulers: memory-aware review and round-robin.

The memory-aware scheduler uses the real Profile/next_review recommendation.
The no-memory scheduler keeps no history and simply cycles through the topics.
Both use the same deterministic answer pattern for the same four 数据结构 topics.
This is a controlled simulation of the review loop, not a human-subject study.
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from learning.courses import BANKS, COURSES, REINFORCEMENT
from learning.memory import Learning
from student_library import STUDENTS

CID = "ds"
STUDENT = list(STUDENTS)[0]
TOPICS = [row[0] for row in BANKS[CID]]
PATTERNS = {
    "图的遍历": [False, False, False, False, True, True, True],
    "拓扑排序": [False, True, True, True],
    "栈和队列": [True, True, True],
    "二叉树": [True, True, True],
}


class Learner:
    def __init__(self):
        self.attempts = {topic: 0 for topic in TOPICS}
        self.streak = {topic: 0 for topic in TOPICS}
        self.mastered_at = {}

    def answer(self, topic):
        index = self.attempts[topic]
        self.attempts[topic] += 1
        pattern = PATTERNS[topic]
        correct = pattern[min(index, len(pattern) - 1)]
        self.streak[topic] = self.streak[topic] + 1 if correct else 0
        if self.streak[topic] >= 3 and topic not in self.mastered_at:
            self.mastered_at[topic] = sum(self.attempts.values())
        return correct

    @property
    def done(self):
        return len(self.mastered_at) == len(TOPICS)


def solution(cid, topic, prompt):
    for row in BANKS[cid]:
        if row[0] == topic and row[1] == prompt:
            return row[3], len(row[2])
    prompt2, options, answer = REINFORCEMENT[cid][topic]
    if prompt2 == prompt:
        return answer, len(options)
    raise ValueError(f"no quiz solution for {cid}/{topic}")


def memory_run():
    learning = Learning(tempfile.mkdtemp(prefix="memory-compare-"))
    profile = learning.profile(STUDENT)
    index = learning.indices[CID]
    learner = Learner()
    steps = []
    for _ in range(60):
        state = profile.course(CID)
        topic = state["recommended"]
        doc = next(d for d in index.docs
                   if d["source"] == COURSES[CID]["source"] and topic in d["section"])
        quiz = profile.make_quiz(CID, topic, doc, None)
        correct = learner.answer(topic)
        answer, count = solution(CID, topic, quiz["prompt"])
        profile.grade(quiz["id"], answer if correct else (answer + 1) % count)
        steps.append({"topic": topic, "correct": correct,
                      "weak_after": profile.course(CID)["weak"]})
        if learner.done:
            break
    return {"mode": "memory", "steps": steps, "total": len(steps),
            "mastered_at": learner.mastered_at,
            "topic_attempts": learner.attempts}


def no_memory_run():
    learner = Learner()
    steps = []
    for step in range(60):
        topic = TOPICS[step % len(TOPICS)]
        correct = learner.answer(topic)
        steps.append({"topic": topic, "correct": correct})
        if learner.done:
            break
    return {"mode": "no_memory", "steps": steps, "total": len(steps),
            "mastered_at": learner.mastered_at,
            "topic_attempts": learner.attempts}


def main():
    result = {
        "course": COURSES[CID]["name"],
        "student": STUDENT,
        "topics": TOPICS,
        "patterns": PATTERNS,
        "memory": memory_run(),
        "no_memory": no_memory_run(),
    }
    out = ROOT / "evaluation" / "memory-comparison.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for mode in ("memory", "no_memory"):
        run = result[mode]
        print(mode, "attempts", run["total"],
              "mastered", run["mastered_at"],
              "per_topic", run["topic_attempts"])
    print("saved", out)


if __name__ == "__main__":
    main()
