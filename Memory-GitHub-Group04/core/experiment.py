import random

PRETEST_SIZE = 10
WITH_MEMORY = "有记忆"
WITHOUT_MEMORY = "无记忆"
MODES = (WITH_MEMORY, WITHOUT_MEMORY)


def pretest_words(vocabulary: list[dict], seen: set[int], seed: int) -> list[dict]:
    """优先从有学习痕迹的词中前测，给新词环节留出词汇。"""
    rng = random.Random(seed)
    familiar = [word for word in vocabulary if word["id"] in seen]
    unseen = [word for word in vocabulary if word["id"] not in seen]
    size = min(PRETEST_SIZE, len(familiar))
    sample = rng.sample(familiar, size) + rng.sample(unseen, PRETEST_SIZE - size)
    rng.shuffle(sample)
    return sample


def assign(pretest: list[tuple[dict, bool]], vocabulary: list[dict], seen: set[int], seed: int):
    tested = {word["id"] for word, _ in pretest}
    mistakes = [word for word, correct in pretest if not correct]
    eligible = [word for word in vocabulary if word["id"] not in seen and word["id"] not in tested]
    fill_count = PRETEST_SIZE - len(mistakes)
    # Allocate the independent new-word list first, then supplement the memory list.
    shuffled = random.Random(seed).sample(eligible, len(eligible))
    return {
        WITH_MEMORY: mistakes + shuffled[PRETEST_SIZE:PRETEST_SIZE + fill_count],
        WITHOUT_MEMORY: shuffled[:PRETEST_SIZE],
    }

