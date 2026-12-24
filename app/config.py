"""路径和时间。测试时用环境变量 WORDS_DATA 指向临时目录，不碰真实记录。"""
import datetime as dt
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_HOME = Path(os.environ.get("WORDS_DATA", ROOT))

WEB = ROOT / "web"
WORDS = Path(os.environ.get("WORDS_LIB", ROOT / "words"))
DATA = _HOME / "data"
DB = DATA / "roots.db"
AUDIO = DATA / "audio"
BACKUP = _HOME / "backup"


def now():
    return dt.datetime.now()


def day_of(moment, start_hour):
    """学习日的编号。凌晨 start_hour 点以前算前一天。"""
    return (moment - dt.timedelta(hours=start_hour)).date().toordinal()


def day_text(day):
    return dt.date.fromordinal(day).isoformat()
