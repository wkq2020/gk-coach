import uuid
from datetime import datetime
from urllib.parse import urlparse

from .knowledge import get_card
from .util import CoachError, clean_text, json_text, json_value, new_id, sha256_text, stable_id, utc_now


def optional_datetime(value, name):
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise CoachError(f"{name} 必须是 ISO 8601 字符串")
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise CoachError(f"{name} 必须是 ISO 8601 日期时间") from error
    return value


def affair_dict(connection, row):
    return {
        "id": row["id"], "title": row["title"], "summary": row["summary"], "url": row["url"],
        "publisher": row["publisher"], "published_at": row["published_at"], "event_at": row["event_at"],
        "fetched_at": row["fetched_at"], "keywords": json_value(row["keywords_json"], []),
        "taxonomy_ids": [item[0] for item in connection.execute("SELECT taxonomy_id FROM affair_tags WHERE affair_id = ? ORDER BY taxonomy_id", (row["id"],))],
        "content_hash": row["content_hash"],
        "versions": [dict(item) for item in connection.execute(
            "SELECT title, summary, url, publisher, published_at, event_at, fetched_at, content_hash FROM affair_versions WHERE affair_id = ? ORDER BY fetched_at, id", (row["id"],)
        )],
    }


class AffairsMixin:
    def ingest_current_affairs(self, arguments):
        records = arguments.get("records")
        if not isinstance(records, list) or not records:
            raise CoachError("records 必须是非空数组")
        if len(records) > 100:
            raise CoachError("单次最多保存 100 条时政记录")
        normalized = []
        for index, record in enumerate(records):
            if not isinstance(record, dict):
                raise CoachError(f"第 {index} 条记录不是对象")
            title = clean_text(record.get("title"), "title", max_length=1000)
            summary = clean_text(record.get("summary"), "summary", max_length=20000)
            url = clean_text(record.get("url"), "url", max_length=2000)
            parsed = urlparse(url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise CoachError("时政原文 url 必须是有效的 http/https 链接")
            publisher = clean_text(record.get("publisher"), "publisher", max_length=500)
            published_at = optional_datetime(record.get("published_at"), "published_at")
            event_at = optional_datetime(record.get("event_at"), "event_at")
            keywords = record.get("keywords") or []
            taxonomy_ids = record.get("taxonomy_ids") or []
            if not isinstance(keywords, list) or not all(isinstance(item, str) for item in keywords):
                raise CoachError("keywords 必须是字符串数组")
            if not isinstance(taxonomy_ids, list) or not all(isinstance(item, str) for item in taxonomy_ids):
                raise CoachError("taxonomy_ids 必须是字符串数组")
            affair_id = record.get("id")
            if affair_id:
                try:
                    affair_id = str(uuid.UUID(affair_id))
                except ValueError as error:
                    raise CoachError("时政 id 必须是 UUID；同一事件多来源更新请复用该 UUID") from error
            else:
                affair_id = stable_id("current-affair", f"{publisher}|{url}|{published_at or ''}")
            content_hash = sha256_text(json_text({
                "title": title, "summary": summary, "url": url, "publisher": publisher,
                "published_at": published_at, "event_at": event_at, "keywords": sorted(set(keywords)),
            }))
            normalized.append({
                "id": affair_id, "title": title, "summary": summary, "url": url, "publisher": publisher,
                "published_at": published_at, "event_at": event_at, "keywords": sorted(set(keywords)),
                "taxonomy_ids": sorted(set(taxonomy_ids)), "content_hash": content_hash,
            })
        now = utc_now()
        result = {"ok": True, "created": 0, "new_versions": 0, "duplicates": 0, "affair_ids": []}
        with self.db.transaction() as connection:
            for record in normalized:
                existing = connection.execute("SELECT * FROM current_affairs WHERE id = ?", (record["id"],)).fetchone()
                if not existing:
                    connection.execute(
                        """INSERT INTO current_affairs(id, title, summary, url, publisher, published_at,
                        event_at, fetched_at, keywords_json, content_hash, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (record["id"], record["title"], record["summary"], record["url"], record["publisher"],
                         record["published_at"], record["event_at"], now, json_text(record["keywords"]), record["content_hash"], now, now),
                    )
                    result["created"] += 1
                elif existing["content_hash"] == record["content_hash"]:
                    result["duplicates"] += 1
                else:
                    connection.execute(
                        """UPDATE current_affairs SET title = ?, summary = ?, url = ?, publisher = ?, published_at = ?,
                        event_at = ?, fetched_at = ?, keywords_json = ?, content_hash = ?, updated_at = ? WHERE id = ?""",
                        (record["title"], record["summary"], record["url"], record["publisher"], record["published_at"],
                         record["event_at"], now, json_text(record["keywords"]), record["content_hash"], now, record["id"]),
                    )
                cursor = connection.execute(
                    """INSERT OR IGNORE INTO affair_versions(id, affair_id, title, summary, url, publisher,
                    published_at, event_at, fetched_at, content_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (new_id(), record["id"], record["title"], record["summary"], record["url"], record["publisher"],
                     record["published_at"], record["event_at"], now, record["content_hash"]),
                )
                if existing and cursor.rowcount:
                    result["new_versions"] += 1
                for taxonomy_id in record["taxonomy_ids"]:
                    connection.execute("INSERT OR IGNORE INTO affair_tags(affair_id, taxonomy_id) VALUES (?, ?)", (record["id"], taxonomy_id))
                result["affair_ids"].append(record["id"])
        result["affair_ids"] = list(dict.fromkeys(result["affair_ids"]))
        result["network_accessed"] = False
        result["message"] = "仅保存用户提供的摘要与元数据；同一事件多来源更新请复用 UUID，历史版本不会静默覆盖"
        return result

    def search_current_affairs(self, arguments):
        query = arguments.get("query", "")
        if not isinstance(query, str):
            raise CoachError("query 必须是字符串")
        limit = arguments.get("limit", 20)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise CoachError("limit 必须是 1..100 的整数")
        values = []
        where = ""
        if query:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where = "WHERE title LIKE ? ESCAPE '\\' OR summary LIKE ? ESCAPE '\\' OR publisher LIKE ? ESCAPE '\\' OR keywords_json LIKE ? ESCAPE '\\'"
            values = [f"%{escaped}%"] * 4
        with self.db.read() as connection:
            rows = connection.execute(f"SELECT * FROM current_affairs {where} ORDER BY COALESCE(published_at, fetched_at) DESC LIMIT ?", values + [limit]).fetchall()
            affairs = [affair_dict(connection, row) for row in rows]
        return {
            "ok": True, "total": len(affairs),
            "records": [{"fact": {"title": item["title"], "summary": item["summary"], "source": {"publisher": item["publisher"], "url": item["url"], "published_at": item["published_at"]}}, "background_explanation": None, "possible_exam_points": item["taxonomy_ids"], **item} for item in affairs],
            "message": "事实可回到原文；背景解释和可能考点必须与事实分开展示，不得把推测写成事实",
        }

    def affair_to_knowledge_card(self, arguments):
        with self.db.read() as connection:
            affair = connection.execute("SELECT * FROM current_affairs WHERE id = ?", (arguments["affair_id"],)).fetchone()
            if not affair:
                raise CoachError("时政记录不存在")
        result = self.save_knowledge_card({
            "concept": arguments["concept"], "content": affair["summary"],
            "pitfalls": arguments.get("pitfalls", "背景解释与可能考点须另行标注，不得混入事实摘要。"),
            "source_name": f"{affair['publisher']}（用户提供摘要的事实来源）", "source_ref": affair["url"],
            "author": arguments["author"], "license": arguments["license"],
            "taxonomy_ids": arguments.get("taxonomy_ids") or [],
        })
        result["affair_id"] = affair["id"]
        result["source_url"] = affair["url"]
        result["message"] = "卡片只使用已保存摘要和原文链接，未复制或抓取新闻全文"
        return result
