import json
import uuid
from datetime import date

from .scheduler import INITIAL, schedule
from .util import CoachError, clean_text, json_text, json_value, new_id, sha256_text, utc_now


def card_hash(card):
    payload = {key: card.get(key) for key in ("concept", "content", "pitfalls", "source_name", "source_ref", "author", "license")}
    payload["taxonomy_ids"] = sorted(card.get("taxonomy_ids") or [])
    payload["question_ids"] = sorted(card.get("question_ids") or [])
    return sha256_text(json_text(payload))


def card_snapshot(row):
    return {
        "id": row["id"], "concept": row["concept"], "content": row["content"], "pitfalls": row["pitfalls"],
        "source_name": row["source_name"], "source_ref": row["source_ref"], "author": row["author"],
        "license": row["license"], "content_hash": row["content_hash"], "origin_id": row["origin_id"],
        "origin_package_id": row["origin_package_id"], "origin_package_version": row["origin_package_version"],
        "local_modified": bool(row["local_modified"]), "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def get_card(connection, card_id, include_notes=False):
    row = connection.execute("SELECT * FROM knowledge_cards WHERE id = ?", (card_id,)).fetchone()
    if not row:
        return None
    card = card_snapshot(row)
    card["taxonomy_ids"] = [item[0] for item in connection.execute("SELECT taxonomy_id FROM card_tags WHERE card_id = ? ORDER BY taxonomy_id", (card_id,))]
    card["question_ids"] = [item[0] for item in connection.execute("SELECT question_id FROM card_question_links WHERE card_id = ? ORDER BY question_id", (card_id,))]
    card["revision"] = connection.execute("SELECT MAX(revision) FROM card_revisions WHERE card_id = ?", (card_id,)).fetchone()[0] or 0
    if include_notes:
        card["private_notes"] = [dict(item) for item in connection.execute("SELECT id, body, created_at, updated_at FROM private_notes WHERE card_id = ? ORDER BY created_at", (card_id,))]
    return card


class KnowledgeMixin:
    def save_knowledge_card(self, arguments):
        concept = clean_text(arguments.get("concept"), "concept", max_length=500)
        content = clean_text(arguments.get("content"), "content", max_length=100000)
        source_name = clean_text(arguments.get("source_name"), "source_name", max_length=500)
        source_ref = clean_text(arguments.get("source_ref"), "source_ref", max_length=2000)
        author = clean_text(arguments.get("author"), "author", max_length=500)
        license_name = clean_text(arguments.get("license"), "license", max_length=200)
        pitfalls = clean_text(arguments.get("pitfalls", ""), "pitfalls", required=False) or ""
        taxonomy_ids = arguments.get("taxonomy_ids") or []
        question_ids = arguments.get("question_ids") or []
        if not isinstance(taxonomy_ids, list) or not all(isinstance(item, str) and item for item in taxonomy_ids):
            raise CoachError("taxonomy_ids 必须是字符串数组")
        if not isinstance(question_ids, list) or not all(isinstance(item, str) for item in question_ids):
            raise CoachError("question_ids 必须是字符串数组")
        card_id = arguments.get("id")
        if card_id:
            try:
                card_id = str(uuid.UUID(card_id))
            except ValueError as error:
                raise CoachError("卡片 id 必须是 UUID") from error
        now = utc_now()
        card = {
            "concept": concept, "content": content, "pitfalls": pitfalls, "source_name": source_name,
            "source_ref": source_ref, "author": author, "license": license_name,
            "taxonomy_ids": sorted(set(taxonomy_ids)), "question_ids": sorted(set(question_ids)),
        }
        content_hash = card_hash(card)
        with self.db.transaction() as connection:
            existing = connection.execute("SELECT * FROM knowledge_cards WHERE id = ?", (card_id,)).fetchone() if card_id else None
            if card_id and not existing:
                raise CoachError("要修订的卡片不存在")
            if not existing:
                card_id = new_id()
                connection.execute(
                    """INSERT INTO knowledge_cards(id, concept, content, pitfalls, source_name, source_ref,
                    author, license, content_hash, local_modified, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)""",
                    (card_id, concept, content, pitfalls, source_name, source_ref, author, license_name, content_hash, now, now),
                )
                revision = 1
                source = "local_create"
                connection.execute(
                    "INSERT INTO reviews(card_id, state, ease_factor, interval_days, repetitions, lapses, due_date, updated_at) VALUES (?, 'learning', 2.5, 0, 0, 0, ?, ?)",
                    (card_id, date.today().isoformat(), now),
                )
            else:
                if existing["content_hash"] == content_hash:
                    return {"ok": True, "card": get_card(connection, card_id), "unchanged": True}
                revision = (connection.execute("SELECT MAX(revision) FROM card_revisions WHERE card_id = ?", (card_id,)).fetchone()[0] or 0) + 1
                local_modified = 1 if existing["origin_package_id"] else existing["local_modified"]
                connection.execute(
                    """UPDATE knowledge_cards SET concept = ?, content = ?, pitfalls = ?, source_name = ?, source_ref = ?,
                    author = ?, license = ?, content_hash = ?, local_modified = ?, updated_at = ? WHERE id = ?""",
                    (concept, content, pitfalls, source_name, source_ref, author, license_name, content_hash, local_modified, now, card_id),
                )
                connection.execute("DELETE FROM card_tags WHERE card_id = ?", (card_id,))
                connection.execute("DELETE FROM card_question_links WHERE card_id = ?", (card_id,))
                source = "local_edit"
            for taxonomy_id in card["taxonomy_ids"]:
                connection.execute("INSERT INTO card_tags(card_id, taxonomy_id) VALUES (?, ?)", (card_id, taxonomy_id))
            for question_id in card["question_ids"]:
                if not connection.execute("SELECT 1 FROM questions WHERE id = ?", (question_id,)).fetchone():
                    raise CoachError(f"关联题目不存在：{question_id}")
                connection.execute("INSERT INTO card_question_links(card_id, question_id) VALUES (?, ?)", (card_id, question_id))
            saved = get_card(connection, card_id)
            connection.execute(
                "INSERT INTO card_revisions(id, card_id, revision, content_hash, snapshot_json, source, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (new_id(), card_id, revision, content_hash, json_text(saved), source, now),
            )
            return {"ok": True, "card": saved, "revision": revision, "unchanged": False}

    def search_knowledge(self, arguments):
        query = arguments.get("query", "")
        if not isinstance(query, str):
            raise CoachError("query 必须是字符串")
        limit = arguments.get("limit", 20)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise CoachError("limit 必须是 1..100 的整数")
        clauses = []
        values = []
        if query:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            clauses.append("(concept LIKE ? ESCAPE '\\' OR content LIKE ? ESCAPE '\\' OR pitfalls LIKE ? ESCAPE '\\')")
            values.extend([f"%{escaped}%"] * 3)
        if arguments.get("taxonomy_id"):
            clauses.append("EXISTS (SELECT 1 FROM card_tags ct WHERE ct.card_id = k.id AND ct.taxonomy_id = ?)")
            values.append(arguments["taxonomy_id"])
        where = "WHERE " + " AND ".join(clauses) if clauses else ""
        with self.db.read() as connection:
            rows = connection.execute(f"SELECT k.id FROM knowledge_cards k {where} ORDER BY k.updated_at DESC LIMIT ?", values + [limit]).fetchall()
            cards = [get_card(connection, row["id"]) for row in rows]
        return {"ok": True, "total": len(cards), "cards": cards, "private_notes_included": False}

    def save_private_note(self, arguments):
        card_id = arguments.get("card_id")
        question_id = arguments.get("question_id")
        if bool(card_id) == bool(question_id):
            raise CoachError("必须且只能提供 card_id 或 question_id 之一")
        body = clean_text(arguments.get("body"), "body", max_length=50000)
        now = utc_now()
        with self.db.transaction() as connection:
            if card_id:
                if not connection.execute("SELECT 1 FROM knowledge_cards WHERE id = ?", (card_id,)).fetchone():
                    raise CoachError("卡片不存在")
                existing = connection.execute("SELECT id FROM private_notes WHERE card_id = ? ORDER BY created_at LIMIT 1", (card_id,)).fetchone()
            else:
                if not connection.execute("SELECT 1 FROM questions WHERE id = ?", (question_id,)).fetchone():
                    raise CoachError("题目不存在")
                existing = connection.execute("SELECT id FROM private_notes WHERE question_id = ? ORDER BY created_at LIMIT 1", (question_id,)).fetchone()
            if existing:
                note_id = existing["id"]
                connection.execute("UPDATE private_notes SET body = ?, updated_at = ? WHERE id = ?", (body, now, note_id))
            else:
                note_id = new_id()
                connection.execute(
                    "INSERT INTO private_notes(id, card_id, question_id, body, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (note_id, card_id, question_id, body, now, now),
                )
        return {"ok": True, "note_id": note_id, "visibility": "private", "message": "个人批注默认排除；公开导出必须逐卡片列入 include_notes_for"}

    def get_due_reviews(self, arguments):
        day = arguments.get("date") or date.today().isoformat()
        date.fromisoformat(day)
        limit = arguments.get("limit", 20)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise CoachError("limit 必须是 1..100 的整数")
        with self.db.read() as connection:
            rows = connection.execute(
                "SELECT r.*, k.concept FROM reviews r JOIN knowledge_cards k ON k.id = r.card_id WHERE r.due_date <= ? ORDER BY r.due_date LIMIT ?",
                (day, limit),
            ).fetchall()
            reviews = []
            for row in rows:
                item = dict(row)
                item["card"] = get_card(connection, row["card_id"])
                reviews.append(item)
        return {"ok": True, "date": day, "total": len(reviews), "reviews": reviews}

    def submit_review(self, arguments):
        rating = arguments["rating"]
        day = arguments.get("date") or date.today().isoformat()
        date.fromisoformat(day)
        now = utc_now()
        with self.db.transaction() as connection:
            row = connection.execute("SELECT * FROM reviews WHERE card_id = ?", (arguments["card_id"],)).fetchone()
            if not row:
                if not connection.execute("SELECT 1 FROM knowledge_cards WHERE id = ?", (arguments["card_id"],)).fetchone():
                    raise CoachError("卡片不存在")
                previous = dict(INITIAL)
                previous["due_date"] = day
            else:
                previous = dict(row)
            next_schedule = schedule(previous, rating, day)
            previous_state = previous.get("state", "learning")
            previous_due = previous.get("due_date", day)
            previous_ease = previous.get("ease_factor", 2.5)
            connection.execute(
                """INSERT INTO reviews(card_id, state, ease_factor, interval_days, repetitions, lapses, due_date, last_reviewed_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(card_id) DO UPDATE SET state = excluded.state, ease_factor = excluded.ease_factor,
                interval_days = excluded.interval_days, repetitions = excluded.repetitions, lapses = excluded.lapses,
                due_date = excluded.due_date, last_reviewed_at = excluded.last_reviewed_at, updated_at = excluded.updated_at""",
                (arguments["card_id"], next_schedule["state"], next_schedule["ease_factor"], next_schedule["interval_days"],
                 next_schedule["repetitions"], next_schedule["lapses"], next_schedule["due_date"], now, now),
            )
            event_id = new_id()
            connection.execute(
                """INSERT INTO review_events(id, card_id, rating, previous_state, new_state, previous_due,
                next_due, previous_ease, new_ease, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (event_id, arguments["card_id"], rating, previous_state, next_schedule["state"], previous_due,
                 next_schedule["due_date"], previous_ease, next_schedule["ease_factor"], now),
            )
        return {"ok": True, "event_id": event_id, "card_id": arguments["card_id"], "rating": rating, "schedule": next_schedule, "message": "forgot 会重置重复次数并重新进入 learning；mastered 也不是永久标签"}
