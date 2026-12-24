"""SQLite 单文件。词库表可以随时重建，学习记录表只追加和更新。"""
import sqlite3
import threading
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
-- 词库（更新词库时重建）
CREATE TABLE IF NOT EXISTS words(word TEXT PRIMARY KEY, kind TEXT, freq REAL, topic TEXT, seq INTEGER, data TEXT);
CREATE TABLE IF NOT EXISTS parts(id TEXT PRIMARY KEY, kind TEXT, main TEXT, seq INTEGER, data TEXT);
-- 学习记录（更新词库时不动）
CREATE TABLE IF NOT EXISTS cards(
  id TEXT PRIMARY KEY, word TEXT, kind TEXT, s REAL, d REAL,
  due INTEGER, last INTEGER, ivl INTEGER, reps INTEGER, lapses INTEGER);
CREATE INDEX IF NOT EXISTS cards_word ON cards(word);
CREATE INDEX IF NOT EXISTS cards_due ON cards(due);
CREATE TABLE IF NOT EXISTS state(
  word TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'new', learned INTEGER,
  relearn INTEGER, known_by TEXT, fav INTEGER NOT NULL DEFAULT 0, screened INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS log(
  id INTEGER PRIMARY KEY, ts REAL, day INTEGER, word TEXT, mode TEXT, step TEXT,
  card TEXT, ok INTEGER, first INTEGER, slip INTEGER DEFAULT 0, answer TEXT, ms INTEGER);
CREATE INDEX IF NOT EXISTS log_day ON log(day);
CREATE INDEX IF NOT EXISTS log_word ON log(word);
CREATE TABLE IF NOT EXISTS part_log(log_id INTEGER, part TEXT, form TEXT, input TEXT, ok INTEGER);
CREATE INDEX IF NOT EXISTS part_log_id ON part_log(log_id);
-- 写错的字母：word 里第 pos 个字符应写 want，写成了 got（空的是漏写）
CREATE TABLE IF NOT EXISTS letter_log(log_id INTEGER, pos INTEGER, want TEXT, got TEXT);
CREATE INDEX IF NOT EXISTS letter_log_id ON letter_log(log_id);
CREATE TABLE IF NOT EXISTS sessions(kind TEXT PRIMARY KEY, data TEXT);
-- 每天在学习页停留的时长，以及当天的计划有没有完成
CREATE TABLE IF NOT EXISTS days(day INTEGER PRIMARY KEY, ms INTEGER NOT NULL DEFAULT 0, done INTEGER NOT NULL DEFAULT 0);
-- 每天在每个环节用了多久：learn 新学、dictate 听写、recall 默写、check 辨义、review 复习、practice 练习
CREATE TABLE IF NOT EXISTS stage_time(day INTEGER, stage TEXT, ms INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(day, stage));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS overrides(day INTEGER, key TEXT, value TEXT, PRIMARY KEY(day, key));
-- 搭配读音的人工试听结果：1 读对，0 读错
CREATE TABLE IF NOT EXISTS audio_check(text TEXT, accent TEXT, ok INTEGER, PRIMARY KEY(text, accent));
"""
RECORDS = ("cards", "state", "log", "part_log", "letter_log", "sessions", "days", "stage_time")

lock = threading.RLock()
_con = None


def connect():
    global _con
    with lock:
        if _con is None:
            config.DATA.mkdir(parents=True, exist_ok=True)
            _con = sqlite3.connect(str(config.DB), check_same_thread=False, isolation_level=None)
            _con.row_factory = sqlite3.Row
            _con.execute("PRAGMA journal_mode=WAL")
            _con.execute("PRAGMA synchronous=FULL")
            prepare(_con)
        return _con


def prepare(con):
    """建好缺少的表。以前没有按天记录，旧的日子用答题用时补上；没有记写错的字母，从当时写的答案补上。"""
    has = lambda name: con.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone()
    old, plain = not has("days"), not has("letter_log")
    con.executescript(SCHEMA)
    if old:
        con.execute("INSERT INTO days(day, ms) SELECT day, SUM(ms) FROM log GROUP BY day")
    if plain:
        from . import study
        for r in con.execute("SELECT id, word, answer FROM log WHERE step IN ('dictate','recall') AND ok=0 AND answer != ''").fetchall():
            con.executemany("INSERT INTO letter_log VALUES(?,?,?,?)", [(r[0], *x) for x in study.wrong_letters(r[1], r[2])])


def close():
    global _con
    with lock:
        if _con is not None:
            _con.close()
            _con = None


@contextmanager
def tx():
    """一次作答涉及的所有改动要么都写入，要么都不写。可以嵌套。"""
    with lock:
        con = connect()
        if con.in_transaction:
            yield con
            return
        con.execute("BEGIN IMMEDIATE")
        try:
            yield con
        except BaseException:
            con.execute("ROLLBACK")
            raise
        con.execute("COMMIT")


def rows(sql, args=()):
    with lock:
        return connect().execute(sql, args).fetchall()


def one(sql, args=()):
    with lock:
        return connect().execute(sql, args).fetchone()


def value(sql, args=(), default=None):
    row = one(sql, args)
    return default if row is None or row[0] is None else row[0]


def run(sql, args=()):
    with tx() as con:
        return con.execute(sql, args)
