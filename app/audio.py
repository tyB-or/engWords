"""发音只用有道。取到的存到本地，听过的断网也能听。"""
import hashlib
import os
import re
import subprocess
import threading
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import config, library

URL = "https://dict.youdao.com/dictvoice?type=%d&audio=%s"
TYPE = {"uk": 1, "us": 2}
CURL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe") if config.WINDOWS else "/usr/bin/curl"
_pool = ThreadPoolExecutor(4)
_locks = {}
_guard = threading.Lock()


KINDS = {".mp3": "audio/mpeg", ".wav": "audio/wav"}


def _base(text, accent):
    slug = re.sub(r"[^a-z]+", "-", text.lower()).strip("-")[:40]
    return config.AUDIO / accent / ("%s-%s" % (slug, hashlib.sha1(text.encode()).hexdigest()[:8]))


def cached(text, accent):
    """已经存在本地的文件，没有返回 None。"""
    base = _base(text, accent)
    for ext in KINDS:
        file = base.with_name(base.name + ext)
        if file.exists():
            return file
    return None


def _kind(data):
    """有道大多给 MP3，英音有些词给 WAV。都不是就当作没有发音。"""
    if len(data) > 500:
        if data[:3] == b"ID3" or (data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
            return ".mp3"
        if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
            return ".wav"
    return None


def _download(text, accent):
    url = URL % (TYPE[accent], urllib.parse.quote(text))
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=6) as r:
            return r.read()
    except urllib.error.HTTPError:
        return b""
    except Exception:
        # 有些 Python 没有配好证书，改用系统自带的 curl 再试一次
        try:
            return subprocess.run([CURL, "-sfL", "-m", "6", "-A", "Mozilla/5.0", url],
                                  capture_output=True, timeout=8).stdout
        except Exception:
            return b""


def fetch(text, accent):
    """返回本地文件路径；取不到返回 None，下次再试。"""
    if accent not in TYPE or text not in library.index.texts:
        return None
    file = cached(text, accent)
    if file:
        return file
    base = _base(text, accent)
    with _guard:
        lock = _locks.setdefault(str(base), threading.Lock())
    with lock:
        file = cached(text, accent)
        if file:
            return file
        data = _download(text, accent)
        ext = _kind(data)
        if ext is None:
            return None
        file = base.with_name(base.name + ext)
        file.parent.mkdir(parents=True, exist_ok=True)
        tmp = file.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(file)
        return file


def prefetch(words, accent):
    """每组开始前先取好发音。读音随词性变化的词，连搭配一起取。"""
    texts = list(words)
    for w in filter(library.mixed, words):
        texts += [c["en"] for s in library.get(w)["senses"] for c in s["coll"]]
    for t in texts:
        if not cached(t, accent):
            _pool.submit(fetch, t, accent)
