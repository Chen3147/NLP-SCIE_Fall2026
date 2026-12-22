import csv
import io
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict, fields
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from core.memory import MASTERED, Memory, answer, correct_mastery, priority
from core.rewards import FEED_COST, SURVIVAL_DAYS, chicken_status

ROOT = Path(__file__).resolve().parents[1]
WORD_FIELDS = ("word", "meaning", "pos", "example")
MEMORY_FIELDS = tuple(f.name for f in fields(Memory))


def study_day() -> date:
    return datetime.now(ZoneInfo("Asia/Shanghai")).date()


def parse_csv(content: bytes) -> list[dict]:
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    if not reader.fieldnames or not set(WORD_FIELDS).issubset(reader.fieldnames):
        raise ValueError("CSV 须包含 word、meaning、pos、example 四列")
    words = {}
    for row in reader:
        item = {field: (row[field] or "").strip() for field in WORD_FIELDS}
        if None in row or any(not value or len(value) > 500 for value in item.values()):
            raise ValueError(f"第 {reader.line_num} 行的列数、空值或字段长度有误")
        item["word"] = item["word"].lower()
        if not item["word"].isascii() or not any(c.isalpha() for c in item["word"]):
            raise ValueError(f"第 {reader.line_num} 行须提供英文词条")
        words[item["word"]] = item
    if not words:
        raise ValueError("CSV 里没有有效词条")
    return list(words.values())


class Database:
    def __init__(self, path: Path = ROOT / "data" / "memory.db"):
        self.path = path

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            yield db

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, review_size INTEGER NOT NULL DEFAULT 10
                );
                CREATE TABLE IF NOT EXISTS words (
                    id INTEGER PRIMARY KEY, word TEXT NOT NULL UNIQUE,
                    meaning TEXT NOT NULL, pos TEXT NOT NULL, example TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS memory (
                    user_id INTEGER NOT NULL REFERENCES users(id), word_id INTEGER NOT NULL REFERENCES words(id),
                    correct_count INTEGER NOT NULL DEFAULT 0, wrong_count INTEGER NOT NULL DEFAULT 0,
                    consecutive_correct INTEGER NOT NULL DEFAULT 0, mastery INTEGER NOT NULL DEFAULT 0
                        CHECK(mastery BETWEEN 0 AND 100),
                    last_review TEXT, next_review TEXT, PRIMARY KEY(user_id, word_id)
                );
                CREATE TABLE IF NOT EXISTS answers (
                    token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
                    word_id INTEGER NOT NULL REFERENCES words(id), day TEXT NOT NULL,
                    correct INTEGER NOT NULL CHECK(correct IN (0, 1)),
                    mode TEXT NOT NULL, submitted TEXT NOT NULL, expected TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS answers_by_user_day ON answers(user_id, day);
                CREATE TABLE IF NOT EXISTS checkins (
                    user_id INTEGER NOT NULL REFERENCES users(id), day TEXT NOT NULL,
                    answered INTEGER NOT NULL DEFAULT 0, correct INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(user_id, day)
                );
                INSERT OR IGNORE INTO users(name) VALUES ('本地学习者');
            """)
        self._migrate_books()
        self.import_words(parse_csv((ROOT / "data" / "vocabulary.csv").read_bytes()))

    def _migrate_books(self):
        with self.connect() as db:
            # SQLite cannot replace the old UNIQUE constraint without rebuilding the table.
            # Retain every word ID so existing memory and answer references survive.
            db.execute("PRAGMA foreign_keys = OFF")
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                CREATE TABLE IF NOT EXISTS books (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER REFERENCES users(id),
                    name TEXT NOT NULL,
                    UNIQUE(user_id, name)
                )
            """)
            db.execute("INSERT OR IGNORE INTO books(id, name) VALUES (0, '默认词库')")
            if not any(column["name"] == "book_id" for column in db.execute("PRAGMA table_info(words)")):
                db.execute("""
                    CREATE TABLE scoped_words (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        book_id INTEGER NOT NULL REFERENCES books(id),
                        word TEXT NOT NULL, meaning TEXT NOT NULL, pos TEXT NOT NULL, example TEXT NOT NULL,
                        UNIQUE(book_id, word)
                    )
                """)
                db.execute("""
                    INSERT INTO scoped_words(id,book_id,word,meaning,pos,example)
                    SELECT id,0,word,meaning,pos,example FROM words
                """)
                db.execute("DROP TABLE words")
                db.execute("ALTER TABLE scoped_words RENAME TO words")
                if db.execute("PRAGMA foreign_key_check").fetchone():
                    raise RuntimeError("词库迁移未通过数据关联检查")
            db.execute("""
                CREATE TABLE IF NOT EXISTS wallets (
                    user_id INTEGER PRIMARY KEY REFERENCES users(id),
                    coins INTEGER NOT NULL DEFAULT 0 CHECK(coins >= 0)
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS chickens (
                    user_id INTEGER PRIMARY KEY REFERENCES users(id),
                    last_fed TEXT NOT NULL,
                    feedings INTEGER NOT NULL DEFAULT 0
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS experiment_exposures (
                    user_id INTEGER NOT NULL REFERENCES users(id),
                    word_id INTEGER NOT NULL REFERENCES words(id) ON DELETE CASCADE,
                    PRIMARY KEY(user_id, word_id)
                )
            """)

    def experiment_seen_words(self, user: int, book: int) -> set[int]:
        rows = self.query("""
            SELECT w.id FROM words w JOIN (
                SELECT word_id FROM memory WHERE user_id=?
                UNION SELECT word_id FROM answers WHERE user_id=?
                UNION SELECT word_id FROM experiment_exposures WHERE user_id=?
            ) seen ON seen.word_id=w.id WHERE w.book_id=?
        """, (user, user, user, book))
        return {row["id"] for row in rows}

    def mark_experiment_seen(self, user: int, word: int):
        with self.connect() as db:
            db.execute("""
                INSERT OR IGNORE INTO experiment_exposures(user_id,word_id)
                SELECT ?,w.id FROM words w JOIN books b ON w.book_id=b.id
                WHERE w.id=? AND (b.id=0 OR b.user_id=?)
            """, (user, word, user))

    def import_words(self, words: list[dict], book: int = 0, *, user: int | None = None) -> int:
        with self.connect() as db:
            if book:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute("SELECT 1 FROM books WHERE id=? AND user_id=?", (book, user)).fetchone():
                    raise ValueError("这本单词书已不可用。")
            return self._insert_words(db, book, words)

    @staticmethod
    def _insert_words(db, book: int, words: list[dict]) -> int:
        cursor = db.executemany("""
            INSERT INTO words(book_id,word,meaning,pos,example)
            VALUES (:book,:word,:meaning,:pos,:example) ON CONFLICT(book_id,word) DO NOTHING
        """, ({**word, "book": book} for word in words))
        return cursor.rowcount

    def import_book(self, user: int, name: str, words: list[dict]) -> tuple[int, int]:
        with self.connect() as db:
            book = self._create_book(db, user, name)
            return book, self._insert_words(db, book, words)

    def profiles(self) -> list[dict]:
        return self.query("SELECT * FROM users ORDER BY id")

    def add_profile(self, name: str):
        name = name.strip()
        if not 1 <= len(name) <= 30:
            raise ValueError("学习档案名称长度须为 1–30")
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO users(name) VALUES (?)", (name,))

    def set_review_size(self, user: int, size: int):
        with self.connect() as db:
            db.execute("UPDATE users SET review_size = ? WHERE id = ?", (size, user))

    def query(self, sql: str, params: tuple = ()) -> list[dict]:
        with self.connect() as db:
            return [dict(row) for row in db.execute(sql, params)]

    def books(self, user: int) -> list[dict]:
        return self.query("""
            SELECT b.*, COUNT(w.id) AS word_count FROM books b LEFT JOIN words w ON b.id=w.book_id
            WHERE b.id=0 OR b.user_id=? GROUP BY b.id ORDER BY b.id
        """, (user,))

    def add_book(self, user: int, name: str) -> int:
        with self.connect() as db:
            return self._create_book(db, user, name)

    @staticmethod
    def _create_book(db, user: int, name: str) -> int:
        name = name.strip()
        if not 1 <= len(name) <= 40:
            raise ValueError("书名须为 1–40 个字符。")
        cursor = db.execute("INSERT INTO books(user_id,name) VALUES (?,?) ON CONFLICT DO NOTHING", (user, name))
        if not cursor.rowcount:
            raise ValueError("当前档案中已有同名单词书。")
        return cursor.lastrowid

    def add_book_word(self, user: int, book: int, word: str, meaning: str, pos: str, example: str):
        word, meaning, pos, example = (value.strip() for value in (word, meaning, pos, example))
        word = word.lower()
        if not word.isascii() or not any(char.isalpha() for char in word):
            raise ValueError("请输入英文单词。")
        if not all((word, meaning, pos, example)):
            raise ValueError("请填写单词、中文释义、词性和例句。")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM books WHERE id=? AND user_id=?", (book, user)).fetchone():
                raise ValueError("这本单词书已不可用。")
            cursor = db.execute("""
                INSERT INTO words(book_id,word,meaning,pos,example)
                VALUES (?,?,?,?,?) ON CONFLICT(book_id,word) DO NOTHING
            """, (book, word, meaning, pos, example))
            if not cursor.rowcount:
                raise ValueError("这本单词书中已有该词。")

    def delete_book(self, user: int, book: int):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM books WHERE id=? AND user_id=?", (book, user)).fetchone():
                raise ValueError("这本单词书已不可用。")
            db.execute("DELETE FROM memory WHERE word_id IN (SELECT id FROM words WHERE book_id=?)", (book,))
            db.execute("DELETE FROM answers WHERE word_id IN (SELECT id FROM words WHERE book_id=?)", (book,))
            db.execute("DELETE FROM words WHERE book_id=?", (book,))
            db.execute("DELETE FROM books WHERE id=?", (book,))

    def words(self, book: int = 0) -> list[dict]:
        return self.query("SELECT * FROM words WHERE book_id=? ORDER BY word", (book,))

    @staticmethod
    def _require_word(db, user: int, word: int):
        row = db.execute("""
            SELECT 1 FROM words w JOIN books b ON w.book_id=b.id
            WHERE w.id=? AND (b.id=0 OR b.user_id=?)
        """, (word, user)).fetchone()
        if row is None:
            raise ValueError("这道题的词条已不可用，请重新开始练习。")

    def memories(self, user: int, today: date, book: int = 0) -> list[dict]:
        rows = self.query(
            "SELECT w.*, m.* FROM memory m JOIN words w ON w.id=m.word_id WHERE m.user_id=? AND w.book_id=?",
            (user, book)
        )
        for row in rows:
            row["priority"] = priority(Memory(**{key: row[key] for key in MEMORY_FIELDS}), today)
        return rows

    @staticmethod
    def _read_memory(db, user: int, word: int) -> Memory:
        row = db.execute(
            "SELECT " + ", ".join(MEMORY_FIELDS) + " FROM memory WHERE user_id=? AND word_id=?",
            (user, word),
        ).fetchone()
        return Memory(**dict(row)) if row else Memory()

    @staticmethod
    def _save_memory(db, user: int, word: int, memory: Memory):
        columns = ", ".join(MEMORY_FIELDS)
        placeholders = ", ".join("?" for _ in MEMORY_FIELDS)
        updates = ", ".join(f"{key}=excluded.{key}" for key in MEMORY_FIELDS)
        db.execute(
            f"INSERT INTO memory(user_id, word_id, {columns}) VALUES (?, ?, {placeholders}) "
            f"ON CONFLICT(user_id,word_id) DO UPDATE SET {updates}",
            (user, word, *asdict(memory).values()),
        )

    def learn(self, user: int, word: int):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._require_word(db, user, word)
            db.execute("INSERT OR IGNORE INTO memory(user_id,word_id) VALUES (?,?)", (user, word))

    def record(self, user: int, word: int, token: str, mode: str, submitted: str, expected: str, today: date) -> bool:
        correct = submitted == expected
        with self.connect() as db:
            # 答题、记忆、打卡和金币共用一个事务，题目令牌防止重复计分。
            db.execute("BEGIN IMMEDIATE")
            self._require_word(db, user, word)
            result = db.execute(
                "INSERT INTO answers VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(token) DO NOTHING",
                (token, user, word, today.isoformat(), int(correct), mode, submitted, expected),
            )
            if result.rowcount:
                if correct:
                    db.execute("""
                        INSERT INTO wallets VALUES (?,1)
                        ON CONFLICT(user_id) DO UPDATE SET coins=coins+1
                    """, (user,))
                self._save_memory(db, user, word, answer(self._read_memory(db, user, word), correct, today))
                db.execute("""
                    INSERT INTO checkins VALUES (?,?,1,?)
                    ON CONFLICT(user_id,day) DO UPDATE SET
                        answered=answered+1, correct=correct+excluded.correct
                """, (user, today.isoformat(), int(correct)))
        return correct

    def adjust(self, user: int, word: int, mastery: int, today: date):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._require_word(db, user, word)
            self._save_memory(db, user, word, correct_mastery(self._read_memory(db, user, word), mastery, today))

    def reset(self, user: int, word: int):
        with self.connect() as db:
            db.execute("DELETE FROM memory WHERE user_id=? AND word_id=?", (user, word))

    def checkins(self, user: int) -> list[dict]:
        return self.query("SELECT day, answered, correct FROM checkins WHERE user_id=? ORDER BY day", (user,))

    def coins(self, user: int) -> int:
        rows = self.query("SELECT coins FROM wallets WHERE user_id=?", (user,))
        return rows[0]["coins"] if rows else 0

    def chicken(self, user: int, today: date) -> dict | None:
        rows = self.query("SELECT * FROM chickens WHERE user_id=?", (user,))
        return chicken_status(rows[0], today) if rows else None

    def adopt_chicken(self, user: int, today: date):
        with self.connect() as db:
            db.execute("""
                INSERT INTO chickens VALUES (?,?,0)
                ON CONFLICT(user_id) DO UPDATE SET last_fed=excluded.last_fed, feedings=0
                WHERE julianday(excluded.last_fed) - julianday(chickens.last_fed) >= ?
            """, (user, today.isoformat(), SURVIVAL_DAYS))

    def feed_chicken(self, user: int, today: date):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM chickens WHERE user_id=?", (user,)).fetchone()
            if not row or not chicken_status(dict(row), today)["alive"]:
                raise ValueError("请先领养吉伊。")
            paid = db.execute("UPDATE wallets SET coins=coins-? WHERE user_id=? AND coins>=?",
                              (FEED_COST, user, FEED_COST))
            if not paid.rowcount:
                raise ValueError(f"喂食需要 {FEED_COST} 枚金币。")
            db.execute("UPDATE chickens SET last_fed=?, feedings=feedings+1 WHERE user_id=?",
                       (today.isoformat(), user))

    def mistakes(self, user: int, book: int = 0) -> list[dict]:
        return self.query("""
            SELECT w.*, a.token, a.submitted, a.expected, a.day FROM answers a
            JOIN words w ON w.id=a.word_id
            WHERE a.correct=0 AND a.user_id=? AND w.book_id=? ORDER BY a.rowid DESC LIMIT 30
        """, (user, book))

    def weak_answer_stats(self, user: int, book: int = 0) -> list[dict]:
        return self.query("""
            SELECT w.word, w.meaning, w.pos, COUNT(*) AS answered, SUM(a.correct) AS correct,
                   COUNT(*) - SUM(a.correct) AS wrong,
                   AVG(a.correct) AS accuracy
            FROM answers a JOIN words w ON a.word_id=w.id
            WHERE a.user_id=? AND w.book_id=?
            GROUP BY w.id
            HAVING COUNT(*) > SUM(a.correct)
            ORDER BY accuracy ASC, wrong DESC, w.id
            LIMIT 5
        """, (user, book))

    def summary(self, user: int, today: date, book: int = 0) -> dict:
        memories = self.memories(user, today, book)
        answers = self.query("""
            SELECT COUNT(*) AS answered, COALESCE(SUM(a.correct),0) AS correct
            FROM answers a JOIN words w ON a.word_id=w.id WHERE a.user_id=? AND w.book_id=?
        """, (user, book))[0]
        return {
            "learned": len(memories),
            "mastered": sum(w["mastery"] >= MASTERED for w in memories),
            **answers,
        }

