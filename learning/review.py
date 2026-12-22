from datetime import datetime, time, timedelta

REVIEW_INTERVALS = (1, 3, 7, 14, 30)


def next_review(attempts, now):
    last = attempts[-1]
    studied = datetime.fromisoformat(last["created_at"]).astimezone(now.tzinfo)
    if not last["result"]:
        return "weak", studied + timedelta(minutes=10)
    streak = 0
    for attempt in reversed(attempts):
        if not attempt["result"]:
            break
        streak += 1
    delay = REVIEW_INTERVALS[min(streak, len(REVIEW_INTERVALS)) - 1]
    due = datetime.combine(studied.date() + timedelta(days=delay), time.min, now.tzinfo)
    return ("mastered" if streak >= 3 else "learning"), due
