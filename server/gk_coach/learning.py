import json
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone

from .actions import build_action_groups
from .questions import answer_dict, normalize_answer, question_dict, valid_answer_keys
from .selection import choose_question_groups
from .util import EXAM_TYPES, CoachError, clean_text, json_text, json_value, new_id, positive_int, utc_now


ERROR_CAUSES = {"knowledge", "reading", "method", "calculation", "time", "careless", "guess"}
ANSWER_RANK = {"official": 0, "institution": 1, "ai": 2, "unknown": 3}


def parse_timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def chosen_answer(connection, question_id):
    question = connection.execute("SELECT options_json, question_type FROM questions WHERE id = ?", (question_id,)).fetchone()
    if not question:
        return None
    option_keys = {option["key"] for option in json_value(question["options_json"], [])}
    answers = [row for row in connection.execute(
        "SELECT * FROM answers WHERE question_id = ? AND answer_type <> 'unknown'", (question_id,)
    ) if valid_answer_keys(normalize_answer(json_value(row["answer_json"], [])), question["question_type"], option_keys)]
    if not answers:
        return None
    answers.sort(key=lambda row: (ANSWER_RANK[row["answer_type"]], row["recorded_at"], row["version"]))
    return answers[0]


def public_snapshot(connection, row):
    snapshot = question_dict(connection, row, include_answers=False)
    snapshot.pop("created_at", None)
    snapshot.pop("updated_at", None)
    return snapshot


def normalized_correct(selected, expected):
    return bool(expected) and sorted(set(selected)) == sorted(set(expected))


def favorite_ids(connection, question_ids):
    if not question_ids:
        return set()
    placeholders = ",".join("?" for _ in question_ids)
    return {row["question_id"] for row in connection.execute(
        f"SELECT question_id FROM favorite_questions WHERE question_id IN ({placeholders})",
        question_ids,
    )}


class LearningMixin:
    def start_mock(self, arguments):
        count = positive_int(arguments.get("count", 10), "count", 1, 200)
        time_limit = positive_int(arguments["time_limit_seconds"], "time_limit_seconds", 60, 86400)
        favorite_only = arguments.get("favorite_only", False)
        if not isinstance(favorite_only, bool):
            raise CoachError("favorite_only 必须是布尔值")
        exclude_hidden_wrong = arguments.get("exclude_hidden_wrong", False)
        if not isinstance(exclude_hidden_wrong, bool):
            raise CoachError("exclude_hidden_wrong 必须是布尔值")
        if not arguments.get("exam_type") and not arguments.get("question_ids") and not favorite_only:
            with self.db.read() as connection:
                profile = connection.execute("SELECT exam_type, exam_name FROM profile WHERE id = 1").fetchone()
            arguments = {**arguments, "exam_type": profile["exam_type"]}
            if profile["exam_type"] == "other" and profile["exam_name"] and not arguments.get("exam_name"):
                arguments["exam_name"] = profile["exam_name"]
        if arguments.get("exam_type") and arguments["exam_type"] not in EXAM_TYPES:
            raise CoachError("不支持的模考考试类型")
        if arguments.get("exam_name") is not None:
            arguments = {**arguments, "exam_name": clean_text(arguments["exam_name"], "具体考试名称", max_length=200)}
        clauses = ["q.archived_at IS NULL"]
        if exclude_hidden_wrong:
            clauses.append("NOT EXISTS (SELECT 1 FROM hidden_wrong_questions hwq WHERE hwq.question_id = q.id)")
        values = []
        if favorite_only:
            clauses.append("EXISTS (SELECT 1 FROM favorite_questions fq WHERE fq.question_id = q.id)")
        for key in ("exam_type", "exam_name", "year", "region", "difficulty", "origin"):
            if arguments.get(key) is not None:
                clauses.append(f"q.{key} = ?")
                values.append(arguments[key])
        if arguments.get("taxonomy_id"):
            clauses.append("EXISTS (SELECT 1 FROM question_tags qt WHERE qt.question_id = q.id AND qt.taxonomy_id = ?)")
            values.append(arguments["taxonomy_id"])
        if arguments.get("module"):
            clauses.append("EXISTS (SELECT 1 FROM question_tags qt JOIN taxonomy t ON t.id = qt.taxonomy_id WHERE qt.question_id = q.id AND t.module = ?)")
            values.append(arguments["module"])
        explicit_ids = arguments.get("question_ids")
        if explicit_ids:
            if not isinstance(explicit_ids, list) or not all(isinstance(item, str) for item in explicit_ids):
                raise CoachError("question_ids 必须是字符串数组")
            placeholders = ",".join("?" for _ in explicit_ids)
            clauses.append(f"q.id IN ({placeholders})")
            values.extend(explicit_ids)
        where = "WHERE " + " AND ".join(clauses) if clauses else ""
        study_task_ids = arguments.get("study_task_ids", [])
        if not isinstance(study_task_ids, list) or len(study_task_ids) > 200 or not all(isinstance(item, str) and item for item in study_task_ids):
            raise CoachError("study_task_ids 必须是最多 200 个任务 ID 的数组")
        study_task_ids = list(dict.fromkeys(study_task_ids))
        with self.db.transaction() as connection:
            if exclude_hidden_wrong and explicit_ids:
                hidden_placeholders = ",".join("?" for _ in explicit_ids)
                hidden_requested = [row[0] for row in connection.execute(
                    f"SELECT question_id FROM hidden_wrong_questions WHERE question_id IN ({hidden_placeholders})", explicit_ids,
                )]
                if hidden_requested:
                    raise CoachError("错题专项包含已隐藏错题，请刷新首页待办后再练习：" + json_text(hidden_requested))
            if study_task_ids:
                placeholders = ",".join("?" for _ in study_task_ids)
                rows = connection.execute(f"SELECT id, status FROM study_tasks WHERE id IN ({placeholders})", study_task_ids).fetchall()
                if len(rows) != len(study_task_ids) or any(row["status"] != "pending" for row in rows):
                    raise CoachError("关联学习任务不存在或已完成，请刷新任务列表")
            rows = connection.execute(f"SELECT q.* FROM questions q {where}", values).fetchall()
            if not rows:
                raise CoachError("没有符合范围的题目，未创建模考")
            by_id = {row["id"]: row for row in rows}
            material_ids = {row["material_id"] for row in rows if row["material_id"]}
            hidden_material_ids = set()
            if material_ids:
                placeholders = ",".join("?" for _ in material_ids)
                extra = connection.execute(
                    f"""SELECT q.*, EXISTS(SELECT 1 FROM hidden_wrong_questions hwq WHERE hwq.question_id = q.id) AS is_hidden_wrong
                    FROM questions q WHERE q.material_id IN ({placeholders}) AND q.archived_at IS NULL""",
                    list(material_ids),
                ).fetchall()
                if exclude_hidden_wrong:
                    hidden_material_ids = {row["material_id"] for row in extra if row["is_hidden_wrong"]}
                    by_id = {question_id: row for question_id, row in by_id.items() if row["material_id"] not in hidden_material_ids}
                for row in extra:
                    if row["material_id"] not in hidden_material_ids:
                        by_id[row["id"]] = row
            if not by_id:
                raise CoachError("符合范围的题组均包含已隐藏错题，已整组退出错题专项")
            groups = defaultdict(list)
            for row in by_id.values():
                groups[f"material:{row['material_id']}" if row["material_id"] else f"question:{row['id']}"].append(row)
            selected, selection, selection_warnings = choose_question_groups(groups, connection, {**arguments, "count": count})
            selected.sort(key=lambda row: (row["material_id"] or "", row["id"]))
            now = parse_timestamp(utc_now())
            mock_id = new_id()
            filters = {key: arguments[key] for key in ("exam_type", "exam_name", "year", "region", "module", "taxonomy_id", "difficulty", "origin", "retest_of", "selection_strategy", "avoid_recent", "allow_repeat", "favorite_only", "exclude_hidden_wrong") if arguments.get(key) is not None}
            filters["selection"] = selection
            if study_task_ids:
                filters["study_task_ids"] = study_task_ids
            if arguments.get("retest_of"):
                original = connection.execute("SELECT id FROM mocks WHERE id = ? AND status = 'finished'", (arguments["retest_of"],)).fetchone()
                if not original:
                    raise CoachError("retest_of 必须指向已完成的模考")
            title = arguments.get("title") or (f"收藏题练习 {date.today().isoformat()}" if favorite_only else f"行测练习 {date.today().isoformat()}")
            connection.execute(
                "INSERT INTO mocks(id, title, status, filters_json, time_limit_seconds, started_at, expires_at) VALUES (?, ?, 'active', ?, ?, ?, ?)",
                (mock_id, title, json_text(filters), time_limit, now.isoformat(timespec="seconds"), (now + timedelta(seconds=time_limit)).isoformat(timespec="seconds")),
            )
            items = []
            for position, row in enumerate(selected, 1):
                answer = chosen_answer(connection, row["id"])
                snapshot = public_snapshot(connection, row)
                answer_snapshot = json_text(answer_dict(answer)) if answer else None
                connection.execute(
                    "INSERT INTO mock_items(mock_id, question_id, position, snapshot_json, answer_snapshot_json) VALUES (?, ?, ?, ?, ?)",
                    (mock_id, row["id"], position, json_text(snapshot), answer_snapshot),
                )
                items.append({"position": position, **snapshot})
            warnings = []
            if len(selected) < count:
                warnings.append(f"可用题目或完整材料题组不足，实际 {len(selected)} 题，请求 {count} 题")
            elif len(selected) > count:
                warnings.append(f"为保留完整材料题组，实际 {len(selected)} 题，超过请求的 {count} 题")
            warnings.extend(selection_warnings)
            if hidden_material_ids:
                warnings.append(f"{len(hidden_material_ids)} 个包含隐藏错题的材料题组已整组排除")
            unscorable = [item["id"] for item in items if connection.execute(
                "SELECT 1 FROM mock_items WHERE mock_id = ? AND question_id = ? AND answer_snapshot_json IS NULL", (mock_id, item["id"])
            ).fetchone()]
            if unscorable:
                warnings.append(f"{len(unscorable)} 题没有可判分答案，将标为未核实且不计入得分")
            return {
                "ok": True, "mock_id": mock_id, "status": "active", "title": title,
                "requested_count": count, "actual_count": len(items), "time_limit_seconds": time_limit,
                "expires_at": (now + timedelta(seconds=time_limit)).isoformat(timespec="seconds"),
                "items": items, "warnings": warnings, "selection": selection, "filters": filters,
                "message": "快照已保存；进行中的模考不返回答案与解析",
            }

    def get_mock(self, arguments):
        mock_id = arguments["mock_id"]
        with self.db.read() as connection:
            mock = connection.execute("SELECT * FROM mocks WHERE id = ?", (mock_id,)).fetchone()
            if not mock:
                raise CoachError("模考不存在")
            if mock["status"] in {"finished", "abandoned"}:
                return self._mock_report(connection, mock_id, include_answers=arguments.get("include_answers", False))
            rows = connection.execute("SELECT * FROM mock_items WHERE mock_id = ? ORDER BY position", (mock_id,)).fetchall()
            attempts = {row["question_id"]: row for row in connection.execute("SELECT * FROM attempts WHERE mock_id = ?", (mock_id,))}
            items = []
            for row in rows:
                item = {"position": row["position"], **json_value(row["snapshot_json"], {})}
                attempt = attempts.get(row["question_id"])
                if attempt:
                    item["attempt"] = {
                        "answer": json_value(attempt["answer_json"], []), "status": attempt["status"],
                        "duration_seconds": attempt["duration_seconds"], "confidence": attempt["confidence"],
                        "marked": bool(attempt["marked"]), "error_cause": attempt["error_cause"],
                    }
                items.append(item)
            favorites = favorite_ids(connection, [item["id"] for item in items])
            for item in items:
                item["is_favorite"] = item["id"] in favorites
            return {
                "ok": True, "mock_id": mock_id, "title": mock["title"], "status": mock["status"],
                "started_at": mock["started_at"], "expires_at": mock["expires_at"], "items": items,
                "message": "恢复成功；判分结果仅在交卷后展示",
            }

    def submit_answer(self, arguments):
        mock_id = arguments["mock_id"]
        question_id = arguments["question_id"]
        selected = normalize_answer(arguments["answer"])
        duration = positive_int(arguments["duration_seconds"], "duration_seconds", 0, 86400)
        confidence = arguments.get("confidence")
        if confidence is not None:
            confidence = positive_int(confidence, "confidence", 1, 5)
        marked = arguments.get("marked", False)
        if not isinstance(marked, bool):
            raise CoachError("marked 必须是布尔值")
        error_cause = arguments.get("error_cause")
        if error_cause is not None and error_cause not in ERROR_CAUSES:
            raise CoachError("error_cause 仅支持 knowledge/reading/method/calculation/time/careless/guess")
        now = utc_now()
        with self.db.transaction() as connection:
            mock = connection.execute("SELECT * FROM mocks WHERE id = ?", (mock_id,)).fetchone()
            item = connection.execute("SELECT * FROM mock_items WHERE mock_id = ? AND question_id = ?", (mock_id, question_id)).fetchone()
            if not mock or not item:
                raise CoachError("模考或试卷题目不存在")
            if mock["status"] != "active":
                raise CoachError("模考已结束，不能修改作答；请创建再测")
            if selected:
                snapshot = json_value(item["snapshot_json"], {})
                option_keys = {option.get("key") for option in snapshot.get("options", [])}
                if not valid_answer_keys(selected, snapshot.get("question_type"), option_keys):
                    raise CoachError("作答选项与本试卷题型不匹配，请使用快照中列出的选项键")
            expired = parse_timestamp(now) > parse_timestamp(mock["expires_at"])
            if expired:
                status = "timeout"
            elif not selected:
                status = "unanswered"
            else:
                status = "answered"
            answer = json_value(item["answer_snapshot_json"], None) if item["answer_snapshot_json"] else None
            is_correct = None
            answer_version = None
            if status == "answered" and answer:
                expected = normalize_answer(answer["answer"])
                if not expected:
                    raise CoachError("答案快照为空，无法判分")
                is_correct = int(normalized_correct(selected, expected))
                answer_version = answer["version"]
            existing = connection.execute("SELECT id, created_at, status FROM attempts WHERE mock_id = ? AND question_id = ?", (mock_id, question_id)).fetchone()
            if expired and existing:
                return {
                    "ok": True, "attempt_id": existing["id"], "mock_id": mock_id, "question_id": question_id,
                    "saved": False, "status": existing["status"], "expired": True, "preserved": True,
                    "message": "已超过时限，保留此前保存的作答，不用超时提交覆盖；此前已判分的记录不受影响",
                }
            values = (json_text(selected), status, is_correct, duration, confidence, int(marked), error_cause, answer_version, now)
            if existing:
                connection.execute(
                    """UPDATE attempts SET answer_json = ?, status = ?, is_correct = ?, duration_seconds = ?,
                    confidence = ?, marked = ?, error_cause = ?, answer_version = ?, submitted_at = ?
                    WHERE mock_id = ? AND question_id = ?""",
                    values + (mock_id, question_id),
                )
                attempt_id = existing["id"]
            else:
                attempt_id = new_id()
                connection.execute(
                    """INSERT INTO attempts(id, mock_id, question_id, answer_json, status, is_correct,
                    duration_seconds, confidence, marked, error_cause, answer_version, created_at, submitted_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (attempt_id, mock_id, question_id, *values[:7], answer_version, now, now),
                )
            return {
                "ok": True, "attempt_id": attempt_id, "mock_id": mock_id, "question_id": question_id,
                "saved": True, "status": status, "expired": expired,
                "message": "原始作答已保存；交卷后返回判分" if not expired else "已超过时限，原始作答按 timeout 保存，不计入得分",
            }

    def finish_mock(self, arguments):
        mock_id = arguments["mock_id"]
        abandoned = arguments.get("abandoned", False)
        if not isinstance(abandoned, bool):
            raise CoachError("abandoned 必须是布尔值")
        now = utc_now()
        with self.db.transaction() as connection:
            mock = connection.execute("SELECT * FROM mocks WHERE id = ?", (mock_id,)).fetchone()
            if not mock:
                raise CoachError("模考不存在")
            if mock["status"] in {"finished", "abandoned"}:
                report = self._mock_report(connection, mock_id, include_answers=True)
                report["already_finished"] = True
                return report
            items = connection.execute("SELECT * FROM mock_items WHERE mock_id = ?", (mock_id,)).fetchall()
            expired = parse_timestamp(now) > parse_timestamp(mock["expires_at"])
            for item in items:
                exists = connection.execute("SELECT 1 FROM attempts WHERE mock_id = ? AND question_id = ?", (mock_id, item["question_id"])).fetchone()
                if not exists:
                    status = "abandoned" if abandoned else ("timeout" if expired else "unanswered")
                    connection.execute(
                        """INSERT INTO attempts(id, mock_id, question_id, answer_json, status, is_correct,
                        duration_seconds, marked, created_at, submitted_at) VALUES (?, ?, ?, '[]', ?, NULL, 0, 0, ?, ?)""",
                        (new_id(), mock_id, item["question_id"], status, now, now),
                    )
            connection.execute("UPDATE mocks SET status = ?, finished_at = ? WHERE id = ?", ("abandoned" if abandoned else "finished", now, mock_id))
            aggregates = connection.execute(
                """SELECT COUNT(CASE WHEN status = 'answered' AND is_correct = 1 THEN 1 END) AS correct,
                COUNT(CASE WHEN status = 'answered' AND is_correct IS NOT NULL THEN 1 END) AS scored
                FROM attempts WHERE mock_id = ?""", (mock_id,)
            ).fetchone()
            correct, scored = aggregates["correct"], aggregates["scored"]
            score = None if abandoned else (round(100 * correct / scored, 2) if scored else None)
            connection.execute("UPDATE mocks SET correct_count = ?, scored_count = ?, score = ? WHERE id = ?", (correct, scored, score, mock_id))
            completed_study_tasks = 0
            filters = json_value(mock["filters_json"], {})
            linked_task_ids = filters.get("study_task_ids", [])
            if linked_task_ids and not abandoned:
                placeholders = ",".join("?" for _ in linked_task_ids)
                cursor = connection.execute(
                    f"UPDATE study_tasks SET status = 'done', completed_at = ? WHERE id IN ({placeholders}) AND status = 'pending'",
                    [now, *linked_task_ids],
                )
                completed_study_tasks = cursor.rowcount
            wrong = [] if abandoned else connection.execute(
                """SELECT * FROM attempts WHERE mock_id = ? AND is_correct = 0
                AND NOT EXISTS (SELECT 1 FROM hidden_wrong_questions hwq WHERE hwq.question_id = attempts.question_id)""",
                (mock_id,),
            ).fetchall()
            task_ids = []
            tomorrow = (date.today() + timedelta(days=1)).isoformat()
            for attempt in wrong:
                duplicate = connection.execute("SELECT id FROM study_tasks WHERE source_mock_id = ? AND question_id = ? AND task_type = 'retake'", (mock_id, attempt["question_id"])).fetchone()
                if not duplicate:
                    task_id = new_id()
                    connection.execute(
                        """INSERT INTO study_tasks(id, task_date, task_type, title, question_id, source_mock_id, created_at)
                        VALUES (?, ?, 'retake', ?, ?, ?, ?)""",
                        (task_id, tomorrow, f"重做错题并核对来源：{attempt['question_id']}", attempt["question_id"], mock_id, now),
                    )
                    task_ids.append(task_id)
            report = self._mock_report(connection, mock_id, include_answers=True)
            report["review_task_ids"] = task_ids
            report["completed_study_tasks"] = completed_study_tasks
            report["message"] = "已放弃模考；原始作答保留，但不计入成绩、错题或薄弱点统计" if abandoned else "判分基于试卷答案快照；AI 答案仍标为 ai，不等于官方结论"
            return report

    def _mock_report(self, connection, mock_id, include_answers=True):
        mock = connection.execute("SELECT * FROM mocks WHERE id = ?", (mock_id,)).fetchone()
        rows = connection.execute("SELECT * FROM mock_items WHERE mock_id = ? ORDER BY position", (mock_id,)).fetchall()
        attempts = {row["question_id"]: row for row in connection.execute("SELECT * FROM attempts WHERE mock_id = ?", (mock_id,))}
        items = []
        module_stats = defaultdict(lambda: {"answered": 0, "correct": 0, "duration_seconds": 0})
        for row in rows:
            item = {"position": row["position"], **json_value(row["snapshot_json"], {})}
            answer = json_value(row["answer_snapshot_json"], None) if row["answer_snapshot_json"] else None
            if include_answers:
                item["reference_answer"] = answer or {"answer_type": "unknown", "answer_status": "unverified"}
                conflicts = connection.execute("SELECT * FROM answers WHERE question_id = ?", (row["question_id"],)).fetchall()
                item["all_answer_versions"] = [answer_dict(value) for value in conflicts]
            attempt = attempts.get(row["question_id"])
            if attempt:
                item["attempt"] = {
                    "id": attempt["id"], "answer": json_value(attempt["answer_json"], []), "status": attempt["status"],
                    "is_correct": None if attempt["is_correct"] is None else bool(attempt["is_correct"]),
                    "duration_seconds": attempt["duration_seconds"], "confidence": attempt["confidence"],
                    "marked": bool(attempt["marked"]), "error_cause": attempt["error_cause"], "answer_version": attempt["answer_version"],
                }
                for tag in item.get("taxonomy", []):
                    if not tag.get("is_primary"):
                        continue
                    stats = module_stats[tag["taxonomy_id"]]
                    if attempt["status"] == "answered" and attempt["is_correct"] is not None:
                        stats["answered"] += 1
                        stats["correct"] += attempt["is_correct"]
                        stats["duration_seconds"] += attempt["duration_seconds"]
            items.append(item)
        for stats in module_stats.values():
            stats["accuracy"] = round(stats["correct"] / stats["answered"], 4) if stats["answered"] else None
            stats["average_duration_seconds"] = round(stats["duration_seconds"] / stats["answered"], 1) if stats["answered"] else None
            stats.pop("duration_seconds", None)
        favorites = favorite_ids(connection, [item["id"] for item in items])
        for item in items:
            item["is_favorite"] = item["id"] in favorites
        return {
            "ok": True, "mock_id": mock_id, "title": mock["title"], "status": mock["status"],
            "started_at": mock["started_at"], "finished_at": mock["finished_at"],
            "correct_count": mock["correct_count"], "scored_count": mock["scored_count"], "score": mock["score"],
            "module_performance": dict(module_stats), "items": items,
            "filters": json_value(mock["filters_json"], {}),
        }

    def get_weakness_report(self, arguments):
        days = positive_int(arguments.get("days", 90), "days", 1, 3650)
        create_plan = arguments.get("create_plan", True)
        if not isinstance(create_plan, bool):
            raise CoachError("create_plan 必须是布尔值")
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
        context = self.db.transaction() if create_plan else self.db.read(snapshot=True)
        with context as connection:
            rows = connection.execute(
                """SELECT a.*, mi.snapshot_json, m.id AS finished_mock_id FROM attempts a
                JOIN mocks m ON m.id = a.mock_id AND m.status = 'finished'
                JOIN mock_items mi ON mi.mock_id = a.mock_id AND mi.question_id = a.question_id
                WHERE a.submitted_at >= ? ORDER BY a.submitted_at""", (cutoff,)
            ).fetchall()
            grouped = defaultdict(list)
            for attempt in rows:
                snapshot = json_value(attempt["snapshot_json"], {})
                for tag in snapshot.get("taxonomy", []):
                    grouped[tag["taxonomy_id"]].append(attempt)
            reports = []
            for taxonomy_id, attempts in grouped.items():
                total = len(attempts)
                scored = [a for a in attempts if a["status"] == "answered" and a["is_correct"] is not None]
                correct = sum(a["is_correct"] for a in scored)
                wrong = [a for a in scored if not a["is_correct"]]
                distinct_questions = {a["question_id"] for a in attempts}
                wrong_by_question = Counter(a["question_id"] for a in wrong)
                repeat_wrong = sum(max(0, count - 1) for count in wrong_by_question.values())
                timeout = sum(a["status"] == "timeout" for a in attempts)
                durations = [a["duration_seconds"] for a in attempts if a["status"] == "answered"]
                confidences = [a["confidence"] for a in attempts if a["confidence"] is not None]
                recent = attempts[-10:]
                previous = attempts[-20:-10]
                def accuracy(values):
                    usable = [a for a in values if a["status"] == "answered" and a["is_correct"] is not None]
                    return sum(a["is_correct"] for a in usable) / len(usable) if usable else None
                recent_accuracy = accuracy(recent)
                previous_accuracy = accuracy(previous)
                change = recent_accuracy - previous_accuracy if recent_accuracy is not None and previous_accuracy is not None else None
                sufficient = total >= 5 and len(distinct_questions) >= 2 and len(scored) >= 5
                accuracy_value = correct / len(scored) if scored else None
                causes = Counter(a["error_cause"] or "unspecified" for a in wrong)
                occasional = bool(wrong) and accuracy_value is not None and accuracy_value >= 0.8 and repeat_wrong == 0 and set(causes).issubset({"careless", "reading", "unspecified"})
                eligible = sufficient and (accuracy_value < 0.8 or repeat_wrong > 0 or timeout / total > 0.2)
                repeat_rate = repeat_wrong / len(wrong) if wrong else 0
                timeout_rate = timeout / total if total else 0
                low_confidence = sum(value <= 2 for value in confidences) / len(confidences) if confidences else 0
                priority = None
                if eligible:
                    priority = round((1 - accuracy_value) * 60 + repeat_rate * 20 + timeout_rate * 10 + max(0, -(change or 0)) * 10 + low_confidence * 5, 2)
                representatives = [{
                    "attempt_id": a["id"], "mock_id": a["mock_id"], "question_id": a["question_id"],
                    "answer": json_value(a["answer_json"], []), "duration_seconds": a["duration_seconds"],
                    "confidence": a["confidence"], "error_cause": a["error_cause"], "submitted_at": a["submitted_at"],
                } for a in wrong[-3:]]
                action = "先复习主考点，再重做错题并进行同类题再测"
                if causes and causes.most_common(1)[0][0] == "calculation":
                    action = "限时重做计算步骤，记录中间量并复核单位"
                elif causes and causes.most_common(1)[0][0] == "reading":
                    action = "逐题标出设问限定词，先复述题干再作答"
                elif causes and causes.most_common(1)[0][0] == "time":
                    action = "进行短时限分组训练，并为单题设置止损时间"
                reports.append({
                    "taxonomy_id": taxonomy_id, "attempts": total, "scored": len(scored), "correct": correct,
                    "wrong": len(wrong), "distinct_questions": len(distinct_questions),
                    "accuracy": round(accuracy_value, 4) if accuracy_value is not None else None,
                    "sample_sufficient": sufficient, "sample_requirement": "至少 5 次可判分作答、2 道不同题目",
                    "repeat_wrong_events": repeat_wrong, "repeat_error_rate": round(repeat_rate, 4),
                    "timeout_rate": round(timeout_rate, 4),
                    "average_duration_seconds": round(sum(durations) / len(durations), 1) if durations else None,
                    "average_confidence": round(sum(confidences) / len(confidences), 2) if confidences else None,
                    "low_confidence_rate": round(low_confidence, 4),
                    "recent_accuracy": round(recent_accuracy, 4) if recent_accuracy is not None else None,
                    "previous_accuracy": round(previous_accuracy, 4) if previous_accuracy is not None else None,
                    "trend_change": round(change, 4) if change is not None else None,
                    "error_causes": dict(causes), "classification": "insufficient" if not sufficient else ("occasional" if occasional else "persistent"),
                    "priority_score": priority, "representative_wrong_attempts": representatives,
                    "suggested_action": action,
                })
            weaknesses = sorted((item for item in reports if item["priority_score"] is not None), key=lambda item: item["priority_score"], reverse=True)[:3]
            plan = self._create_seven_day_plan(connection, weaknesses) if create_plan else []
            return {
                "ok": True, "window_days": days, "knowledge_points": sorted(reports, key=lambda item: item["taxonomy_id"]),
                "top_weaknesses": weaknesses, "seven_day_plan": plan,
                "message": "样本不足只报告数据，不判定薄弱；偶发失误与持续薄弱分开。分数是透明规则优先级，不是能力分。",
            }

    def _create_seven_day_plan(self, connection, weaknesses):
        if not weaknesses:
            return []
        created = []
        now = utc_now()
        today = date.today()
        specifications = [
            (1, "knowledge", "复习核心概念与易错点"),
            (2, "retake", "不看答案重做代表性错题"),
            (3, "practice", "完成同类针对性练习"),
            (4, "knowledge", "复盘错误证据并补齐方法"),
            (5, "practice", "限时同类练习并记录信心"),
            (6, "retake", "二次重做错题，核对是否重复犯错"),
            (7, "retest", "进行阶段再测并回流诊断"),
        ]
        for offset, task_type, action in specifications:
            weakness = weaknesses[min((offset - 1) // 2, len(weaknesses) - 1)]
            representative = weakness["representative_wrong_attempts"][0] if weakness["representative_wrong_attempts"] else None
            title = f"第 {offset} 天｜{weakness['taxonomy_id']}｜{action}"
            task_date = (today + timedelta(days=offset - 1)).isoformat()
            duplicate = connection.execute(
                "SELECT id FROM study_tasks WHERE task_date = ? AND task_type = ? AND taxonomy_id = ? AND title = ?",
                (task_date, task_type, weakness["taxonomy_id"], title),
            ).fetchone()
            if duplicate:
                task_id = duplicate["id"]
            else:
                task_id = new_id()
                connection.execute(
                    """INSERT INTO study_tasks(id, task_date, task_type, title, taxonomy_id, question_id, source_mock_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (task_id, task_date, task_type, title, weakness["taxonomy_id"],
                     representative["question_id"] if representative and task_type in {"retake", "retest"} else None,
                     representative["mock_id"] if representative else None, now),
                )
            created.append({"id": task_id, "date": task_date, "type": task_type, "taxonomy_id": weakness["taxonomy_id"], "title": title})
        return created

    def get_progress(self, arguments):
        days = positive_int(arguments.get("days", 30), "days", 1, 3650)
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
        today = date.today().isoformat()
        with self.db.read(snapshot=True) as connection:
            mocks = [dict(row) for row in connection.execute("SELECT * FROM mocks WHERE status = 'finished' AND finished_at >= ? ORDER BY finished_at", (cutoff,))]
            for mock in mocks:
                mock["filters"] = json_value(mock.pop("filters_json"), {})
            attempts = connection.execute(
                """SELECT a.status, a.is_correct, a.duration_seconds FROM attempts a
                JOIN mocks m ON m.id = a.mock_id AND m.status = 'finished' WHERE a.submitted_at >= ?""", (cutoff,)
            ).fetchall()
            scored = [row for row in attempts if row["status"] == "answered" and row["is_correct"] is not None]
            tasks = [dict(row) for row in connection.execute("SELECT * FROM study_tasks WHERE task_date <= ? ORDER BY task_date, created_at", ((date.today() + timedelta(days=7)).isoformat(),))]
            profile = connection.execute("SELECT exam_type, exam_name FROM profile WHERE id = 1").fetchone()
            tasks, action_groups = build_action_groups(connection, tasks, profile)
            due = connection.execute("SELECT COUNT(*) FROM reviews WHERE due_date <= ?", (today,)).fetchone()[0]
            retests = []
            for mock in mocks:
                original_id = mock["filters"].get("retest_of")
                if original_id:
                    original = connection.execute("SELECT id, score FROM mocks WHERE id = ?", (original_id,)).fetchone()
                    if original and original["score"] is not None and mock["score"] is not None:
                        retests.append({"mock_id": mock["id"], "original_mock_id": original_id, "original_score": original["score"], "retest_score": mock["score"], "retained": mock["score"] >= original["score"]})
            return {
                "ok": True, "window_days": days,
                "finished_mocks": len(mocks),
                "abandoned_mocks": connection.execute("SELECT COUNT(*) FROM mocks WHERE status = 'abandoned' AND finished_at >= ?", (cutoff,)).fetchone()[0],
                "average_score": round(sum(mock["score"] for mock in mocks if mock["score"] is not None) / sum(mock["score"] is not None for mock in mocks), 2) if any(mock["score"] is not None for mock in mocks) else None,
                "answered_scored": len(scored),
                "accuracy": round(sum(row["is_correct"] for row in scored) / len(scored), 4) if scored else None,
                "average_duration_seconds": round(sum(row["duration_seconds"] for row in scored) / len(scored), 1) if scored else None,
                "mocks": mocks, "due_reviews": due, "tasks_next_7_days": tasks, "action_groups": action_groups,
                "retests": retests, "retest_retention_rate": round(sum(item["retained"] for item in retests) / len(retests), 4) if retests else None,
            }

    def complete_study_task(self, arguments):
        done = arguments.get("done", True)
        if not isinstance(done, bool):
            raise CoachError("done 必须是布尔值")
        with self.db.transaction() as connection:
            cursor = connection.execute("UPDATE study_tasks SET status = ?, completed_at = ? WHERE id = ?", ("done" if done else "pending", utc_now() if done else None, arguments["task_id"]))
            if not cursor.rowcount:
                raise CoachError("学习任务不存在")
        return {"ok": True, "task_id": arguments["task_id"], "done": done}
