"""路径、系统和时间。测试时用环境变量 WORDS_DATA 指向临时目录，不碰真实记录。"""
import datetime as dt
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAC, WINDOWS = sys.platform == "darwin", sys.platform == "win32"
PACKED = getattr(sys, "frozen", False)       # 打包成应用以后运行


def _home():
    """学习记录放在哪里。用源码运行时在项目文件夹里；打包成应用后放到系统给应用存数据的地方，换新版本不会丢。"""
    if not PACKED:
        return ROOT
    if MAC:
        return Path.home() / "Library" / "Application Support" / "engWords"
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "engWords"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "engWords"


_HOME = Path(os.environ.get("WORDS_DATA") or _home())

WEB = ROOT / "web"
WORDS = Path(os.environ.get("WORDS_LIB", ROOT / "words"))
DATA = _HOME / "data"
DB = DATA / "roots.db"
AUDIO = DATA / "audio"
BACKUP = _HOME / "backup"
PLACE = str(DATA if PACKED else ROOT)        # 用来认出已经开着的是不是同一个程序


def now():
    return dt.datetime.now()


def day_of(moment, start_hour):
    """学习日的编号。凌晨 start_hour 点以前算前一天。"""
    return (moment - dt.timedelta(hours=start_hour)).date().toordinal()


def day_text(day):
    return dt.date.fromordinal(day).isoformat()
