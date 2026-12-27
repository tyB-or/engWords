"""手机访问的密码。只存加密后的密码和登录凭证，放在 data/phone.json，不进学习记录的备份。"""
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import subprocess
import threading
import time

from . import config

SHORTEST, LONGEST = 6, 100
ROUNDS = 300_000
KEEP = 30 * 86400          # 登录一次管 30 天
TRIES, LOCK = 5, 300       # 连续输错 5 次，锁 5 分钟
CROWD = 40                 # 换着地址试也不行：5 分钟内所有手机加起来最多错这么多次
DEVICES = 50
now = time.time            # 测试时换掉

_guard = threading.RLock()
_wrong = {}                # 地址 -> [连续错了几次, 最后一次的时间]
_misses = []


class Refused(ValueError):
    """密码不对或已经锁住。"""


def _file():
    return config.DATA / "phone.json"


def _read():
    try:
        d = json.loads(_file().read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(d):
    config.DATA.mkdir(parents=True, exist_ok=True)
    tmp = _file().with_suffix(".part")
    tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(d, f)
    tmp.replace(_file())


def _hash(password, salt, rounds):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), rounds).hex()


def _mark(token):
    return hashlib.sha256(token.encode()).hexdigest()


def enabled():
    with _guard:
        return bool(_read().get("hash"))


def set_password(password):
    """设置或修改密码。已经登录的手机都要重新输入。"""
    if not isinstance(password, str) or not SHORTEST <= len(password) <= LONGEST:
        raise ValueError("密码至少 %d 位" % SHORTEST if not isinstance(password, str) or len(password) < SHORTEST else "密码太长")
    salt = secrets.token_hex(16)
    with _guard:
        _write({"salt": salt, "rounds": ROUNDS, "hash": _hash(password, salt, ROUNDS), "tokens": {}, "port": _read().get("port")})
        _wrong.clear()
        _misses.clear()


def turn_off():
    """关闭手机访问：密码和所有登录一起删掉，只留端口，下次打开网址不变。"""
    with _guard:
        _write({"port": _read().get("port")})


def port():
    with _guard:
        return _read().get("port")


def keep_port(n):
    with _guard:
        d = _read()
        if d.get("port") != n:
            _write(dict(d, port=n))


def login(address, password):
    """密码对就返回登录凭证，不对就抛出 Refused。"""
    with _guard:                  # 一个一个验，同时来很多次也不会多试
        d, t = _read(), now()
        if not d.get("hash"):
            raise Refused("手机访问已经关闭")
        _misses[:] = [x for x in _misses if t - x < LOCK]
        for a in [a for a, (_, at) in _wrong.items() if t - at >= LOCK]:
            del _wrong[a]
        n = _wrong.get(address, [0, 0])[0]
        if n >= TRIES or len(_misses) >= CROWD:
            at = _wrong[address][1] if n >= TRIES else _misses[0]
            raise Refused("输错太多次，请 %d 分钟后再试" % max(1, -int(-(LOCK - (t - at)) // 60)))
        good = isinstance(password, str) and len(password) <= LONGEST and hmac.compare_digest(_hash(password, d["salt"], d["rounds"]), d["hash"])
        if not good:
            _wrong[address] = [n + 1, t]
            _misses.append(t)
            left = TRIES - n - 1
            raise Refused("密码不对，还可以试 %d 次" % left if left else "输错太多次，请 %d 分钟后再试" % (LOCK // 60))
        _wrong.pop(address, None)
        token = secrets.token_urlsafe(32)
        tokens = {k: x for k, x in d["tokens"].items() if x > t}
        tokens[_mark(token)] = t + KEEP
        d["tokens"] = dict(sorted(tokens.items(), key=lambda kv: kv[1])[-DEVICES:])
        _write(d)
        return token


def valid(token):
    with _guard:
        d = _read()
        return bool(token and d.get("hash")) and d["tokens"].get(_mark(token), 0) > now()


def _output(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


HOME_NETS = [ipaddress.ip_network(x) for x in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")]


def _lan():
    """Windows 和 Linux 上，电脑在局域网里的地址。正在上网的那块网卡排在最前。"""
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))           # 只是问系统会走哪块网卡，不会发出数据
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    return [x for x in dict.fromkeys(found) if any(ipaddress.ip_address(x) in n for n in HOME_NETS)]


def hosts():
    """手机上可以输入的地址：先是电脑在 Wi-Fi 里的地址，再是电脑的名字。代理软件的虚拟网卡不算。"""
    if not config.MAC:
        return _lan()
    out = []
    for block in re.split(r"\n(?=\S)", _output("/sbin/ifconfig")):
        if re.match(r"en\d+:", block) and "status: active" in block:
            out += re.findall(r"\n\s+inet (\d+\.\d+\.\d+\.\d+) .*broadcast", block)
    out = [x for x in out if not x.startswith("169.254.")]
    name = _output("/usr/sbin/scutil", "--get", "LocalHostName").strip()
    return out + ([name + ".local"] if out and re.fullmatch(r"[A-Za-z0-9-]+", name) else [])
