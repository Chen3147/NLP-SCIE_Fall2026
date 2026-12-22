from datetime import date, timedelta

FEED_COST = 5
SURVIVAL_DAYS = 3


def chicken_status(row: dict, today: date) -> dict:
    deadline = date.fromisoformat(row["last_fed"]) + timedelta(days=SURVIVAL_DAYS)
    feedings = row["feedings"]
    level = min(feedings // 3, 3)
    stage = ("婴儿吉伊", "抱抱小鸭", "读书吉伊", "探险吉伊")[level]
    return {
        "alive": today < deadline,
        "deadline": deadline,
        "feedings": feedings,
        "stage": stage,
        "level": level,
    }

