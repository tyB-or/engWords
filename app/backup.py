"""按设置自动备份，默认每天一次、保留 30 份。恢复或清空之前先另存一份当前记录。"""
import datetime as dt
import re
import sqlite3
import urllib.parse
from pathlib import Path

from . import config, db, library, settings

DAILY = re.compile(r"roots-\d{4}-\d{2}-\d{2}\.db$")
NAME = re.compile(r"[a-z]+-[\d-]+\.db$")


def folder():
    """备份存在哪里。自选的文件夹用不了时（例如移动硬盘没插）先存到默认位置，不能因此没有备份。"""
    own = settings.base()["backup_dir"]
    if own and settings.writable(own):
        return Path(own)
    config.BACKUP.mkdir(parents=True, exist_ok=True)
    return config.BACKUP


def problem():
    own = settings.base()["backup_dir"]
    return "自选的文件夹现在用不了（%s），备份先存到默认位置。" % own if own and not settings.writable(own) else ""


def _copy(target):
    tmp = target.with_suffix(".part")
    if tmp.exists():
        tmp.unlink()
    with db.lock:
        dest = sqlite3.connect(str(tmp))
        try:
            db.connect().backup(dest)
            dest.execute("PRAGMA journal_mode=DELETE")     # 备份要能单独打开，不依赖 -wal、-shm 文件
        finally:
            dest.close()
    tmp.replace(target)
    for tail in ("-wal", "-shm"):      # 转换格式后系统可能留下这两个附属文件，已经没用
        side = tmp.with_name(tmp.name + tail)
        if side.exists():
            side.unlink()
    return target.name


def daily():
    """离上次自动备份够久了才备份，并删掉超出份数的最旧的自动备份。手动备份和恢复前另存的不删。"""
    s, today = settings.base(), settings.today()
    if not s["backup_every"]:
        return None
    here = folder()
    target = here / ("roots-%s.db" % config.day_text(today))
    since = {"roots-%s.db" % config.day_text(today - i) for i in range(s["backup_every"])}
    if any((here / n).exists() for n in since):
        return None
    name = _copy(target)
    old = sorted(f for f in here.glob("roots-*.db") if DAILY.match(f.name))
    for f in old[:-s["backup_keep"]]:
        f.unlink()
    return name


def save(prefix="manual"):
    stem, n = "%s-%s" % (prefix, config.now().strftime("%Y-%m-%d-%H%M%S")), 1
    here = folder()
    target = here / (stem + ".db")
    while target.exists():      # 同一秒内的两份备份不能互相覆盖
        n += 1
        target = here / ("%s-%d.db" % (stem, n))
    return _copy(target)


def listing():
    kinds = {"roots": "自动", "manual": "手动", "before": "恢复或清空前"}
    out = []
    for f in folder().glob("*.db"):
        if not NAME.match(f.name):      # 自选的文件夹里可能有别的文件
            continue
        st = f.stat()
        out.append({"name": f.name, "kind": kinds.get(f.name.split("-")[0], "其他"), "size": st.st_size,
                    "time": dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"), "ts": st.st_mtime})
    return sorted(out, key=lambda x: -x["ts"])


def _uri(path):
    """SQLite 要的文件网址。Windows 的 C:/ 前面要多一个斜杠。"""
    return "file://" + urllib.parse.quote(path if path.startswith("/") else "/" + path, safe="/:")


def restore(name):
    file = folder() / name
    if not NAME.match(name) or not file.is_file():
        raise ValueError("找不到这份备份")
    src = sqlite3.connect(_uri(file.as_posix()) + "?mode=ro&immutable=1", uri=True)
    try:
        if src.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("这份备份已损坏，没有恢复")
        tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"cards", "state", "log"} <= tables:
            raise ValueError("这份文件不是学习记录备份")
        safety = save("before")
        with db.lock:
            mine = [tuple(r) for r in db.rows("SELECT key, value FROM settings WHERE key LIKE 'backup_%'")]
            src.backup(db.connect())
            db.connect().execute("PRAGMA journal_mode=WAL")
            db.prepare(db.connect())
            # 备份存哪里、留几份按现在的，不跟着旧记录变回去
            with db.tx() as con:
                con.execute("DELETE FROM settings WHERE key LIKE 'backup_%'")
                con.executemany("INSERT INTO settings VALUES(?,?)", mine)
    finally:
        src.close()
    # 备份里的词库可能是旧的，以 words 文件夹为准重新导入
    db.run("DELETE FROM meta WHERE key='lib'")
    library.load()
    return safety


def clear():
    """清空学习记录。词库、设置和试听结果保留。"""
    safety = save("before")
    with db.tx() as con:
        for t in db.RECORDS:
            con.execute("DELETE FROM " + t)
    return safety
