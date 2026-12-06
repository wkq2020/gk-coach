from datetime import date, timedelta


INITIAL = {
    "state": "learning",
    "ease_factor": 2.5,
    "interval_days": 0,
    "repetitions": 0,
    "lapses": 0,
}


def schedule(previous, rating, review_date=None):
    if rating not in {"forgot", "hard", "good", "easy"}:
        raise ValueError("未知复习评分")
    current = dict(INITIAL if previous is None else previous)
    day = date.fromisoformat(review_date or date.today().isoformat())
    ease = float(current["ease_factor"])
    repetitions = int(current["repetitions"])
    interval = int(current["interval_days"])
    lapses = int(current["lapses"])
    quality = {"forgot": 1, "hard": 3, "good": 4, "easy": 5}[rating]
    ease = max(1.3, ease + (0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02)))
    if rating == "forgot":
        repetitions = 0
        interval = 1
        lapses += 1
        state = "learning"
    else:
        repetitions += 1
        if rating == "hard":
            interval = max(1, round(interval * 1.2)) if interval else 1
        elif repetitions == 1:
            interval = 2 if rating == "easy" else 1
        elif repetitions == 2:
            interval = 7 if rating == "easy" else 6
        else:
            multiplier = ease * (1.3 if rating == "easy" else 1)
            interval = max(1, round(max(interval, 1) * multiplier))
        if repetitions >= 4 and interval >= 30:
            state = "mastered"
        elif repetitions >= 2:
            state = "review"
        else:
            state = "learning"
    return {
        "state": state,
        "ease_factor": round(ease, 4),
        "interval_days": interval,
        "repetitions": repetitions,
        "lapses": lapses,
        "due_date": (day + timedelta(days=interval)).isoformat(),
        "review_date": day.isoformat(),
    }
