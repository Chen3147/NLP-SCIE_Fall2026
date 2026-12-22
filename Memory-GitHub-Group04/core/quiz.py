import random
from uuid import uuid4


ENGLISH_TO_CHINESE = "看英文选中文"
CHINESE_TO_ENGLISH = "看中文选英文"
SPELLING = "拼写测试"
PRACTICE_TYPES = (ENGLISH_TO_CHINESE, CHINESE_TO_ENGLISH, SPELLING)


def make_question(word: dict, vocabulary: list[dict], rng=None, *,
                  kind: str = ENGLISH_TO_CHINESE, fallback=()) -> dict:
    rng = rng or random
    field = "meaning" if kind == ENGLISH_TO_CHINESE else "word"
    correct = word[field]
    if kind == SPELLING:
        return {"word": word, "prompt": f"请根据中文释义「{word['meaning']}」拼写英文单词。",
                "options": [], "answer": correct, "token": uuid4().hex, "kind": kind}
    distractors = {}
    for candidate in vocabulary:
        if candidate[field] != correct and (field != "word" or candidate["meaning"] != word["meaning"]):
            distractors.setdefault(candidate[field], candidate["pos"])
    preferred = [meaning for meaning, pos in distractors.items() if pos == word["pos"]]
    options = rng.sample(preferred, min(3, len(preferred)))
    remaining = sorted(set(distractors) - set(options))
    options += rng.sample(remaining, min(3 - len(options), len(remaining)))
    if len(options) < 3:
        extras = sorted({candidate[field] for candidate in fallback
                         if candidate[field] != correct and candidate[field] not in options
                         and (field != "word" or candidate["meaning"] != word["meaning"])})
        options += rng.sample(extras, min(3 - len(options), len(extras)))
    options.append(correct)
    rng.shuffle(options)
    return {
        "word": word,
        "prompt": (f"“{word['word']}” 的中文释义是什么？" if field == "meaning"
                   else f"与中文释义「{word['meaning']}」对应的英文单词是什么？"),
        "kind": kind,
        "options": options,
        "answer": correct,
        "token": uuid4().hex,
    }

