import random

from .util import CoachError


def _history(connection, question_ids):
    history = {}
    if not question_ids:
        return history
    placeholders = ",".join("?" for _ in question_ids)
    rows = connection.execute(
        f"""SELECT a.question_id, a.is_correct, a.submitted_at FROM attempts a
        JOIN mocks m ON m.id = a.mock_id AND m.status = 'finished'
        WHERE a.question_id IN ({placeholders})
        ORDER BY a.question_id, a.submitted_at, a.rowid""",
        question_ids,
    ).fetchall()
    for row in rows:
        stats = history.setdefault(row["question_id"], {"attempts": 0, "wrong": 0, "last_seen": "", "last_wrong": "", "latest_correct": None})
        stats["attempts"] += 1
        stats["wrong"] += row["is_correct"] == 0
        stats["last_seen"] = row["submitted_at"]
        stats["latest_correct"] = row["is_correct"]
        if row["is_correct"] == 0:
            stats["last_wrong"] = row["submitted_at"]
    return history


def _recent_questions(connection, avoid_recent):
    if not avoid_recent:
        return set()
    rows = connection.execute(
        """SELECT DISTINCT mi.question_id FROM mock_items mi
        JOIN mocks m ON m.id = mi.mock_id
        WHERE m.status = 'finished' AND m.rowid IN (
            SELECT rowid FROM mocks WHERE status = 'finished' ORDER BY finished_at DESC, rowid DESC LIMIT ?
        )""",
        (avoid_recent,),
    ).fetchall()
    return {row["question_id"] for row in rows}


def _fit_groups(group_list, count):
    selected = []
    for group in group_list:
        group.sort(key=lambda row: row["id"])
        if len(selected) + len(group) <= count:
            selected.extend(group)
        if len(selected) == count:
            break
    if not selected:
        smallest = min(group_list, key=len)
        if smallest[0]["material_id"]:
            selected.extend(smallest)
    return selected


def _hidden_wrong(connection, question_ids):
    if not question_ids:
        return set()
    placeholders = ",".join("?" for _ in question_ids)
    return {row[0] for row in connection.execute(
        f"SELECT question_id FROM hidden_wrong_questions WHERE question_id IN ({placeholders})", question_ids,
    )}


def choose_question_groups(groups, connection, arguments):
    strategy = arguments.get("selection_strategy", "smart")
    if strategy not in {"smart", "random"}:
        raise CoachError("selection_strategy 仅支持 smart/random")
    avoid_recent = arguments.get("avoid_recent", 3)
    if isinstance(avoid_recent, bool) or not isinstance(avoid_recent, int) or not 0 <= avoid_recent <= 100:
        raise CoachError("avoid_recent 必须是 0..100 的整数")
    allow_repeat = arguments.get("allow_repeat", True)
    if not isinstance(allow_repeat, bool):
        raise CoachError("allow_repeat 必须是布尔值")
    count = arguments["count"]
    group_list = list(groups.values())
    random.Random(arguments.get("random_seed")).shuffle(group_list)
    if strategy == "random":
        return _fit_groups(group_list, count), {"strategy": "random"}, []

    candidate_ids = sorted({row["id"] for group in group_list for row in group})
    history = _history(connection, candidate_ids)
    hidden_wrong = _hidden_wrong(connection, candidate_ids)
    recent_ids = _recent_questions(connection, avoid_recent)
    eligible = []
    for group in group_list:
        ids = [row["id"] for row in group]
        stats = [history.get(question_id, {"attempts": 0, "wrong": 0, "last_seen": "", "last_wrong": "", "latest_correct": None}) for question_id in ids]
        if not allow_repeat and any(item["attempts"] for item in stats):
            continue
        visible_wrong = [item for question_id, item in zip(ids, stats) if question_id not in hidden_wrong]
        if any(item["attempts"] == 0 for item in stats):
            category = 0
            timestamp = ""
        elif any(item["wrong"] and item["latest_correct"] != 1 for item in visible_wrong):
            category = 1
            timestamp = max(item["last_wrong"] for item in visible_wrong if item["wrong"] and item["latest_correct"] != 1)
        else:
            category = 2
            timestamp = max(item["last_seen"] for item in stats)
        recent = bool(set(ids) & recent_ids)
        eligible.append((category, int(recent), timestamp, group, stats))
    if not eligible:
        raise CoachError("没有符合“不重复”条件的未作答试题，未创建模考")
    eligible.sort(key=lambda item: (item[0], item[1], item[2]))
    selected = _fit_groups([item[3] for item in eligible], count)
    if not selected:
        raise CoachError("没有符合当前策略的可用题目，未创建模考")
    selected_history = [history.get(row["id"], {"attempts": 0, "wrong": 0, "last_seen": "", "last_wrong": "", "latest_correct": None}) for row in selected]
    selected_unseen = sum(item["attempts"] == 0 for item in selected_history)
    selected_repeated = sum(item["attempts"] > 0 for item in selected_history)
    selected_recent = sum(row["id"] in recent_ids for row in selected)
    selected_review = sum(
        row["id"] not in hidden_wrong and history.get(row["id"], {}).get("wrong", 0) > 0 and history[row["id"]].get("latest_correct") != 1
        for row in selected
    )
    selected_hidden_wrong = sum(row["id"] in hidden_wrong for row in selected)
    candidate_questions = sum(len(item[3]) for item in eligible)
    candidate_unseen = sum(member["attempts"] == 0 for item in eligible for member in item[4])
    selection = {
        "strategy": strategy, "avoid_recent": avoid_recent, "allow_repeat": allow_repeat,
        "candidate_questions": candidate_questions, "candidate_unseen": candidate_unseen,
        "selected_unseen": selected_unseen, "selected_repeated": selected_repeated,
        "selected_recent": selected_recent, "selected_review": selected_review,
        "selected_hidden_wrong": selected_hidden_wrong,
    }
    warnings = []
    if selected_repeated:
        warnings.append(f"本场包含 {selected_repeated} 道已作答试题；未作答题和近期避让已优先，但候选题不足")
    if selected_hidden_wrong:
        warnings.append(f"其中 {selected_hidden_wrong} 道为已隐藏错题，仅作为普通已做题参与，不再按错题优先")
    if selected_recent:
        warnings.append(f"其中 {selected_recent} 道来自最近 {avoid_recent} 场已完成模考；可能因新题不足或完整材料题组而保留")
    if not allow_repeat and len(selected) < count:
        warnings.append("严格不重复模式已排除所有含作答记录的题目及对应材料题组")
    return selected, selection, warnings
