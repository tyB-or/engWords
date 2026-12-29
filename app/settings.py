"""设置。每个数量既可以只改今天，也可以以后都这样。"""
import json
import os
import tempfile

from . import config, db

DEFAULTS = {
    "new_per_day": 50,       # 每天新词（单词）
    "review_cap": 50,        # 每天最多复习（单词），0 表示不限
    "backlog_limit": 50,     # 积压超过多少单词就挪回新词，None 表示关闭
    "mix": "both",           # both 两种都学，split 只学可拆的词，whole 只学整词
    "dictation": True,
    "autoplay": True,
    "coll_play": False,      # 读完单词接着读第一条搭配
    "key_sound": True,
    "key_voice": "mech2",
    "effects": True,         # 写错、写对时的声音
    "effect_voice": "classic",
    "accent": "uk",
    "rate": 1.0,
    "dictation_plays": 2,
    "retention": 0.9,
    "day_start": 4,
    "n_dictate": 20,         # 薄弱专练、随时练每次练多少个，None 表示全部
    "n_recall": 20,
    "n_check": 20,
    "n_today": None,
    "n_quiz": 20,
    "quiz_step": "recall",   # 随机抽查考什么
    "backup_every": 1,       # 隔几天自动备份一次，0 表示关闭
    "backup_keep": 30,       # 自动备份保留几份
    "backup_dir": None,      # 备份存在哪个文件夹，None 表示默认位置
}
AMOUNTS = ("n_dictate", "n_recall", "n_check", "n_today", "n_quiz", "quiz_step")
DAILY = ("new_per_day", "review_cap", "backlog_limit")


class BadSetting(ValueError):
    pass


def _int(low, high):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v) or not low <= v <= high:
            raise BadSetting("请输入 %d 到 %d 之间的整数" % (low, high))
        return int(v)
    return check


def _amount(v):
    return None if v is None else _int(1, 100000)(v)


def _float(low, high):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
            raise BadSetting("请输入 %s 到 %s 之间的数" % (low, high))
        return float(v)
    return check


def _choice(*options):
    def check(v):
        if v not in options:
            raise BadSetting("没有这个选项")
        return v
    return check


def _bool(v):
    if not isinstance(v, bool):
        raise BadSetting("只能是开或关")
    return v


def writable(folder):
    """实际写一个临时文件试试：只看权限位，查不出系统没授权或磁盘只读。"""
    try:
        with tempfile.TemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def _folder(v):
    if v is None:
        return None
    if not isinstance(v, str) or not v.strip().strip("'\""):
        raise BadSetting("请输入文件夹的位置")
    path = os.path.expanduser(v.strip().strip("'\""))
    if not os.path.isabs(path):
        raise BadSetting("请输入完整位置，例如 D:\\备份" if config.WINDOWS else "请输入完整位置，以 / 或 ~ 开头")
    path = os.path.normpath(path)
    if not os.path.isdir(path):
        raise BadSetting("找不到这个文件夹，请先建好")
    if not writable(path):
        raise BadSetting("这个文件夹不能写入，请换一个")
    return None if path == str(config.BACKUP) else path


CHECK = {
    "new_per_day": _int(0, 1000),
    "review_cap": _int(0, 10000),
    "backlog_limit": lambda v: None if v is None else _int(0, 100000)(v),
    "mix": _choice("both", "split", "whole"),
    "dictation": _bool,
    "autoplay": _bool,
    "coll_play": _bool,
    "key_sound": _bool,
    "key_voice": _choice("mech1", "mech2", "old", "laptop", "click", "thock", "block", "bubble", "typewriter"),
    "effects": _bool,
    "effect_voice": _choice("classic", "bell", "marimba", "game", "piano", "soft"),
    "accent": _choice("uk", "us"),
    "rate": _float(0.5, 1.5),
    "dictation_plays": _int(1, 5),
    "retention": _float(0.7, 0.97),
    "day_start": _int(0, 12),
    "n_dictate": _amount,
    "n_recall": _amount,
    "n_check": _amount,
    "n_today": _amount,
    "n_quiz": _amount,
    "quiz_step": _choice("dictate", "recall", "check"),
    "backup_every": _choice(0, 1, 3, 7),
    "backup_keep": _int(1, 365),
    "backup_dir": _folder,
}


def base():
    out = dict(DEFAULTS)
    for r in db.rows("SELECT key, value FROM settings"):
        if r["key"] in out:
            out[r["key"]] = json.loads(r["value"])
    return out


def today():
    return config.day_of(config.now(), base()["day_start"])


def current():
    """今天实际生效的设置。"""
    out = base()
    day = config.day_of(config.now(), out["day_start"])
    for r in db.rows("SELECT key, value FROM overrides WHERE day=?", (day,)):
        if r["key"] in out:
            out[r["key"]] = json.loads(r["value"])
    return out


def overridden():
    return [r["key"] for r in db.rows("SELECT key FROM overrides WHERE day=?", (today(),))]


def save(changes, only_today=False):
    clean = {}
    for key, v in changes.items():
        if key not in CHECK:
            raise BadSetting("没有这个设置：%s" % key)
        clean[key] = CHECK[key](v)
    with db.tx() as con:
        day = today()
        for key, v in clean.items():
            if only_today and key in DAILY:
                con.execute("INSERT OR REPLACE INTO overrides VALUES(?,?,?)", (day, key, json.dumps(v)))
            else:
                con.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(v)))
                con.execute("DELETE FROM overrides WHERE day=? AND key=?", (day, key))
    return current()
