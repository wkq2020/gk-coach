import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .assets import normalize_assets, preserve_assets_on_rollback, store_asset_bytes
from .questions import extract_markdown_assets, question_hash
from .util import CoachError, json_text, json_value, utc_now


SCHEMA_VERSION = 8

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    exam_type TEXT NOT NULL DEFAULT 'national' CHECK (exam_type IN ('national', 'provincial', 'xuanxiao', 'linxuan', 'public_institution', 'other')),
    exam_name TEXT,
    syllabus_version TEXT,
    region TEXT,
    target_year INTEGER,
    daily_minutes INTEGER NOT NULL DEFAULT 60 CHECK (daily_minutes BETWEEN 1 AND 1440),
    stage TEXT NOT NULL DEFAULT 'foundation',
    modules_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS taxonomy (
    id TEXT NOT NULL,
    version TEXT NOT NULL,
    parent_id TEXT,
    name TEXT NOT NULL,
    module TEXT NOT NULL,
    aliases_json TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL,
    license TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (id, version)
);

CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY,
    stem TEXT NOT NULL,
    options_json TEXT NOT NULL,
    question_type TEXT NOT NULL CHECK (question_type IN ('single', 'multiple', 'judgment')),
    exam_type TEXT NOT NULL CHECK (exam_type IN ('national', 'provincial', 'xuanxiao', 'linxuan', 'public_institution', 'other')),
    exam_name TEXT,
    syllabus_version TEXT,
    year INTEGER,
    region TEXT,
    session TEXT,
    material_id TEXT,
    material TEXT,
    difficulty INTEGER CHECK (difficulty BETWEEN 1 AND 5),
    origin TEXT NOT NULL CHECK (origin IN ('genuine', 'simulated', 'adapted', 'unknown')),
    assets_json TEXT NOT NULL DEFAULT '[]',
    usage_note TEXT NOT NULL,
    license TEXT,
    share_allowed INTEGER NOT NULL DEFAULT 0 CHECK (share_allowed IN (0, 1)),
    content_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_questions_archived ON questions(archived_at);
CREATE INDEX IF NOT EXISTS idx_questions_filters ON questions(exam_type, year, region);
CREATE INDEX IF NOT EXISTS idx_questions_material ON questions(material_id);

CREATE TABLE IF NOT EXISTS question_sources (
    id TEXT PRIMARY KEY,
    question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    ref TEXT NOT NULL,
    usage_note TEXT NOT NULL,
    license TEXT,
    recorded_at TEXT NOT NULL,
    UNIQUE(question_id, name, ref)
);

CREATE TABLE IF NOT EXISTS answers (
    id TEXT PRIMARY KEY,
    question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    answer_json TEXT NOT NULL,
    explanation TEXT NOT NULL DEFAULT '',
    assets_json TEXT NOT NULL DEFAULT '[]',
    answer_type TEXT NOT NULL CHECK (answer_type IN ('official', 'institution', 'ai', 'unknown')),
    version TEXT NOT NULL,
    credibility_note TEXT NOT NULL DEFAULT '',
    source_name TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    answer_hash TEXT NOT NULL,
    UNIQUE(question_id, answer_hash)
);
CREATE INDEX IF NOT EXISTS idx_answers_question ON answers(question_id);

CREATE TABLE IF NOT EXISTS question_tags (
    question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    taxonomy_id TEXT NOT NULL,
    is_primary INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
    PRIMARY KEY (question_id, taxonomy_id)
);
CREATE INDEX IF NOT EXISTS idx_question_tags_taxonomy ON question_tags(taxonomy_id);

CREATE TABLE IF NOT EXISTS knowledge_cards (
    id TEXT PRIMARY KEY,
    concept TEXT NOT NULL,
    content TEXT NOT NULL,
    pitfalls TEXT NOT NULL DEFAULT '',
    source_name TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    author TEXT NOT NULL,
    license TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    origin_id TEXT,
    origin_package_id TEXT,
    origin_package_version TEXT,
    local_modified INTEGER NOT NULL DEFAULT 0 CHECK (local_modified IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cards_origin ON knowledge_cards(origin_package_id, origin_id);

CREATE TABLE IF NOT EXISTS card_tags (
    card_id TEXT NOT NULL REFERENCES knowledge_cards(id) ON DELETE CASCADE,
    taxonomy_id TEXT NOT NULL,
    PRIMARY KEY (card_id, taxonomy_id)
);
CREATE INDEX IF NOT EXISTS idx_card_tags_taxonomy ON card_tags(taxonomy_id);

CREATE TABLE IF NOT EXISTS card_revisions (
    id TEXT PRIMARY KEY,
    card_id TEXT NOT NULL REFERENCES knowledge_cards(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    content_hash TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    source TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(card_id, revision)
);

CREATE TABLE IF NOT EXISTS card_question_links (
    card_id TEXT NOT NULL REFERENCES knowledge_cards(id) ON DELETE CASCADE,
    question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    PRIMARY KEY (card_id, question_id)
);

CREATE TABLE IF NOT EXISTS private_notes (
    id TEXT PRIMARY KEY,
    card_id TEXT REFERENCES knowledge_cards(id) ON DELETE CASCADE,
    question_id TEXT REFERENCES questions(id) ON DELETE CASCADE,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK ((card_id IS NOT NULL) <> (question_id IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS reviews (
    card_id TEXT PRIMARY KEY REFERENCES knowledge_cards(id) ON DELETE CASCADE,
    state TEXT NOT NULL CHECK (state IN ('learning', 'review', 'mastered')),
    ease_factor REAL NOT NULL DEFAULT 2.5,
    interval_days INTEGER NOT NULL DEFAULT 0,
    repetitions INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    due_date TEXT NOT NULL,
    last_reviewed_at TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reviews_due ON reviews(due_date);

CREATE TABLE IF NOT EXISTS review_events (
    id TEXT PRIMARY KEY,
    card_id TEXT NOT NULL REFERENCES knowledge_cards(id) ON DELETE CASCADE,
    rating TEXT NOT NULL CHECK (rating IN ('forgot', 'hard', 'good', 'easy')),
    previous_state TEXT NOT NULL,
    new_state TEXT NOT NULL,
    previous_due TEXT NOT NULL,
    next_due TEXT NOT NULL,
    previous_ease REAL NOT NULL,
    new_ease REAL NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mocks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'finished', 'abandoned')),
    filters_json TEXT NOT NULL,
    time_limit_seconds INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    finished_at TEXT,
    correct_count INTEGER,
    scored_count INTEGER,
    score REAL
);

CREATE TABLE IF NOT EXISTS mock_items (
    mock_id TEXT NOT NULL REFERENCES mocks(id) ON DELETE CASCADE,
    question_id TEXT NOT NULL REFERENCES questions(id),
    position INTEGER NOT NULL,
    snapshot_json TEXT NOT NULL,
    answer_snapshot_json TEXT,
    PRIMARY KEY (mock_id, question_id),
    UNIQUE(mock_id, position)
);

CREATE TABLE IF NOT EXISTS attempts (
    id TEXT PRIMARY KEY,
    mock_id TEXT NOT NULL REFERENCES mocks(id) ON DELETE CASCADE,
    question_id TEXT NOT NULL REFERENCES questions(id),
    answer_json TEXT,
    status TEXT NOT NULL CHECK (status IN ('answered', 'unanswered', 'timeout', 'abandoned')),
    is_correct INTEGER CHECK (is_correct IN (0, 1)),
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    confidence INTEGER CHECK (confidence BETWEEN 1 AND 5),
    marked INTEGER NOT NULL DEFAULT 0 CHECK (marked IN (0, 1)),
    error_cause TEXT CHECK (error_cause IN ('knowledge', 'reading', 'method', 'calculation', 'time', 'careless', 'guess')),
    answer_version TEXT,
    created_at TEXT NOT NULL,
    submitted_at TEXT NOT NULL,
    UNIQUE(mock_id, question_id)
);
CREATE INDEX IF NOT EXISTS idx_attempts_question ON attempts(question_id, submitted_at);
CREATE INDEX IF NOT EXISTS idx_attempts_mock ON attempts(mock_id);

CREATE TABLE IF NOT EXISTS hidden_wrong_questions (
    question_id TEXT PRIMARY KEY REFERENCES questions(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS favorite_questions (
    question_id TEXT PRIMARY KEY REFERENCES questions(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_favorite_questions_updated ON favorite_questions(updated_at);

CREATE TABLE IF NOT EXISTS study_tasks (
    id TEXT PRIMARY KEY,
    task_date TEXT NOT NULL,
    task_type TEXT NOT NULL CHECK (task_type IN ('knowledge', 'review', 'retake', 'practice', 'retest')),
    title TEXT NOT NULL,
    custom_title INTEGER NOT NULL DEFAULT 0 CHECK (custom_title IN (0, 1)),
    taxonomy_id TEXT,
    question_id TEXT REFERENCES questions(id),
    card_id TEXT REFERENCES knowledge_cards(id),
    source_mock_id TEXT REFERENCES mocks(id),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done')),
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_date ON study_tasks(task_date, status);

CREATE TABLE IF NOT EXISTS current_affairs (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    url TEXT NOT NULL,
    publisher TEXT NOT NULL,
    published_at TEXT,
    event_at TEXT,
    fetched_at TEXT NOT NULL,
    keywords_json TEXT NOT NULL DEFAULT '[]',
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_affairs_published ON current_affairs(published_at);

CREATE TABLE IF NOT EXISTS affair_versions (
    id TEXT PRIMARY KEY,
    affair_id TEXT NOT NULL REFERENCES current_affairs(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    url TEXT NOT NULL,
    publisher TEXT NOT NULL,
    published_at TEXT,
    event_at TEXT,
    fetched_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    UNIQUE(affair_id, content_hash)
);

CREATE TABLE IF NOT EXISTS affair_tags (
    affair_id TEXT NOT NULL REFERENCES current_affairs(id) ON DELETE CASCADE,
    taxonomy_id TEXT NOT NULL,
    PRIMARY KEY (affair_id, taxonomy_id)
);

CREATE TABLE IF NOT EXISTS imported_packages (
    id TEXT PRIMARY KEY,
    pack_id TEXT NOT NULL,
    version TEXT NOT NULL,
    checksum TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    UNIQUE(pack_id, version, checksum)
);

CREATE TABLE IF NOT EXISTS imported_objects (
    object_type TEXT NOT NULL,
    object_id TEXT NOT NULL,
    pack_id TEXT NOT NULL,
    pack_version TEXT NOT NULL,
    original_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    merge_history_json TEXT NOT NULL DEFAULT '[]',
    imported_at TEXT NOT NULL,
    PRIMARY KEY(object_type, object_id)
);

CREATE TABLE IF NOT EXISTS daily_practice_activities (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    activity_id TEXT NOT NULL,
    practice_type TEXT NOT NULL,
    difficulty TEXT CHECK (difficulty IN ('easy', 'medium', 'hard')),
    label TEXT NOT NULL,
    focus TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL,
    source_ref TEXT NOT NULL DEFAULT '',
    source_date TEXT NOT NULL DEFAULT '',
    completed_at TEXT NOT NULL,
    UNIQUE(task_id, activity_id)
);
CREATE INDEX IF NOT EXISTS idx_daily_activities_type_time ON daily_practice_activities(practice_type, completed_at DESC);
CREATE INDEX IF NOT EXISTS idx_daily_activities_hash ON daily_practice_activities(content_hash, completed_at DESC);
"""


class Database:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.migrate()

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    def migrate(self):
        with closing(self.connect()) as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            table = connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
            ).fetchone()
            version = 0
            if table:
                row = connection.execute("SELECT MAX(version) AS version FROM schema_migrations").fetchone()
                version = row["version"] or 0
            if version > SCHEMA_VERSION:
                raise RuntimeError(f"数据库版本 {version} 高于插件支持的 {SCHEMA_VERSION}")
            if version < 1:
                connection.executescript(SCHEMA)
                connection.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                    (SCHEMA_VERSION, utc_now()),
                )
                connection.execute(
                    "INSERT INTO profile(id, updated_at) VALUES (1, ?)", (utc_now(),)
                )
                version = SCHEMA_VERSION
            if version < 2:
                self._migrate_exam_types(connection)
            if version < 3:
                columns = {row[1] for row in connection.execute("PRAGMA table_info(questions)")}
                if "archived_at" not in columns:
                    connection.execute("ALTER TABLE questions ADD COLUMN archived_at TEXT")
                connection.execute("CREATE INDEX IF NOT EXISTS idx_questions_archived ON questions(archived_at)")
                connection.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (3, ?)", (utc_now(),))
            if version < 4:
                columns = {row[1] for row in connection.execute("PRAGMA table_info(answers)")}
                if "assets_json" not in columns:
                    connection.execute("ALTER TABLE answers ADD COLUMN assets_json TEXT NOT NULL DEFAULT '[]'")
                self._migrate_answer_assets(connection)
                connection.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (4, ?)", (utc_now(),))
            if version < 5:
                table = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'study_tasks'").fetchone()
                if table:
                    columns = {row[1] for row in connection.execute("PRAGMA table_info(study_tasks)")}
                    if "custom_title" not in columns:
                        connection.execute("ALTER TABLE study_tasks ADD COLUMN custom_title INTEGER NOT NULL DEFAULT 0")
                connection.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (5, ?)", (utc_now(),))
            if version < 6:
                connection.executescript("""
                CREATE TABLE IF NOT EXISTS favorite_questions (
                    question_id TEXT PRIMARY KEY REFERENCES questions(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_favorite_questions_updated ON favorite_questions(updated_at);
                """)
                connection.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (6, ?)", (utc_now(),))
            if version < 7:
                connection.executescript("""
                CREATE TABLE IF NOT EXISTS hidden_wrong_questions (
                    question_id TEXT PRIMARY KEY REFERENCES questions(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL
                );
                """)
                connection.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (7, ?)", (utc_now(),))
            if version < 8:
                connection.executescript("""
                CREATE TABLE IF NOT EXISTS daily_practice_activities (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    activity_id TEXT NOT NULL,
                    practice_type TEXT NOT NULL,
                    difficulty TEXT CHECK (difficulty IN ('easy', 'medium', 'hard')),
                    label TEXT NOT NULL,
                    focus TEXT NOT NULL DEFAULT '',
                    summary TEXT NOT NULL DEFAULT '',
                    content_hash TEXT NOT NULL,
                    source_ref TEXT NOT NULL DEFAULT '',
                    source_date TEXT NOT NULL DEFAULT '',
                    completed_at TEXT NOT NULL,
                    UNIQUE(task_id, activity_id)
                );
                CREATE INDEX IF NOT EXISTS idx_daily_activities_type_time ON daily_practice_activities(practice_type, completed_at DESC);
                CREATE INDEX IF NOT EXISTS idx_daily_activities_hash ON daily_practice_activities(content_hash, completed_at DESC);
                """)
                connection.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (8, ?)", (utc_now(),))
            connection.commit()

    def _migrate_answer_assets(self, connection):
        written_assets = []
        try:
            rows = connection.execute("SELECT id, question_id, explanation, source_name, source_ref FROM answers WHERE assets_json = '[]'").fetchall()
            for row in rows:
                record = extract_markdown_assets({"explanation": row["explanation"]})
                if not record.get("explanation_assets"):
                    continue
                source_refs = [item["ref"] for item in connection.execute("SELECT ref FROM question_sources WHERE question_id = ?", (row["question_id"],))]
                candidates = []
                for ref in source_refs:
                    path = Path(ref)
                    if path.is_absolute() and path.parent.is_dir() and path.parent not in candidates:
                        candidates.append(path.parent)
                for base in candidates:
                    defaults = {
                        "base_dir": str(base), "import_root": str(base),
                        "source_name": row["source_name"], "source_ref": row["source_ref"],
                    }
                    try:
                        assets = normalize_assets(record["explanation_assets"], defaults, role="explanation")
                    except (CoachError, OSError, ValueError, TypeError):
                        continue
                    for asset in assets:
                        data = Path(asset["path"]).read_bytes()
                        ref, _, mime = store_asset_bytes(self.path.parent, data, written_assets)
                        asset["ref"] = ref
                        asset["mime"] = mime
                        asset.pop("path", None)
                        asset.pop("_bytes", None)
                    connection.execute(
                        "UPDATE answers SET explanation = ?, assets_json = ? WHERE id = ?",
                        (record["explanation"], json_text(assets), row["id"]),
                    )
                    snapshots = connection.execute(
                        "SELECT mock_id, answer_snapshot_json FROM mock_items WHERE question_id = ? AND answer_snapshot_json IS NOT NULL",
                        (row["question_id"],),
                    ).fetchall()
                    for snapshot_row in snapshots:
                        snapshot = json_value(snapshot_row["answer_snapshot_json"], {})
                        if snapshot.get("id") != row["id"]:
                            continue
                        snapshot["explanation"] = record["explanation"]
                        snapshot["assets"] = assets
                        connection.execute(
                            "UPDATE mock_items SET answer_snapshot_json = ? WHERE mock_id = ? AND question_id = ?",
                            (json_text(snapshot), snapshot_row["mock_id"], row["question_id"]),
                        )
                    break
        except BaseException:
            preserve_assets_on_rollback(written_assets)
            raise

    def _migrate_exam_types(self, connection):
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("PRAGMA legacy_alter_table = ON")
        connection.execute("BEGIN IMMEDIATE")
        try:
            for table in ("questions", "profile"):
                marker = f"CREATE TABLE IF NOT EXISTS {table} ("
                start = SCHEMA.index(marker)
                end = SCHEMA.index(");", start) + 2
                ddl = SCHEMA[start:end].replace(marker, f"CREATE TABLE {table}_new (")
                connection.execute(f"ALTER TABLE {table} RENAME TO {table}_v1")
                connection.execute(ddl)
            connection.execute(
                """INSERT INTO questions_new(
                id, stem, options_json, question_type, exam_type, exam_name, syllabus_version,
                year, region, session, material_id, material, difficulty, origin, assets_json,
                usage_note, license, share_allowed, content_hash, created_at, updated_at
                )
                SELECT id, stem, options_json, question_type, exam_type,
                CASE exam_type WHEN 'national' THEN '国考' WHEN 'provincial' THEN '省考' ELSE exam_type END,
                NULL, year, region, session, material_id, material, difficulty, origin, assets_json,
                usage_note, license, share_allowed, content_hash, created_at, updated_at FROM questions_v1"""
            )
            connection.execute(
                """INSERT INTO profile_new(id, exam_type, exam_name, syllabus_version, region,
                target_year, daily_minutes, stage, modules_json, updated_at)
                SELECT id, exam_type, CASE exam_type WHEN 'national' THEN '国考' WHEN 'provincial' THEN '省考' ELSE exam_type END,
                NULL, region, target_year, daily_minutes, stage, modules_json, updated_at FROM profile_v1"""
            )
            for row in connection.execute("SELECT id, stem, options_json, question_type, exam_type, exam_name, material FROM questions_new").fetchall():
                digest = question_hash({
                    "stem": row["stem"], "options": json_value(row["options_json"], []),
                    "question_type": row["question_type"], "exam_type": row["exam_type"],
                    "exam_name": row["exam_name"], "material": row["material"],
                })
                connection.execute("UPDATE questions_new SET content_hash = ? WHERE id = ?", (digest, row["id"]))
            connection.execute("DROP TABLE questions_v1")
            connection.execute("DROP TABLE profile_v1")
            connection.execute("ALTER TABLE questions_new RENAME TO questions")
            connection.execute("ALTER TABLE profile_new RENAME TO profile")
            connection.execute("CREATE INDEX IF NOT EXISTS idx_questions_filters ON questions(exam_type, year, region)")
            connection.execute("CREATE INDEX IF NOT EXISTS idx_questions_material ON questions(material_id)")
            connection.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (2, ?)", (utc_now(),))
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.execute("PRAGMA legacy_alter_table = OFF")
            connection.execute("PRAGMA foreign_keys = ON")
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise RuntimeError(f"考试分类迁移后外键校验失败：{violations[:3]}")

    @contextmanager
    def transaction(self):
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    @contextmanager
    def read(self, snapshot=False):
        connection = self.connect()
        try:
            if snapshot:
                connection.execute("BEGIN")
            yield connection
            if snapshot:
                connection.commit()
        except BaseException:
            if snapshot:
                connection.rollback()
            raise
        finally:
            connection.close()
