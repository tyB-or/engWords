#!/usr/bin/env python3
"""词根拼词的后端入口。电脑页面只监听本机；在设置里设了密码，才另开一个服务给手机用。不需要安装依赖。"""
import argparse
import gzip
import ipaddress
import json
import mimetypes
import re
import sys
import threading
import traceback
import urllib.parse
import urllib.request
import webbrowser
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app import access, audio, backup, config, db, estimate, library, phone, settings, stats, study

PORTS = range(8765, 8775)
PHONE_PORTS = range(8780, 8800)
APP = "engwords"


def word_page(word):
    w = library.get(word)
    if w is None:
        raise KeyError(word)
    same = library.related(word)[0]
    levels = study.levels()
    family = [dict(d, level=levels.get(d["word"])) for d in library.family(word)]
    st = study.state_of(word)
    accent = settings.current()["accent"]
    checks = {r["text"]: bool(r["ok"]) for r in db.rows("SELECT text, ok FROM audio_check WHERE accent=?", (accent,))}
    senses = []
    for s in w["senses"]:
        coll = [dict(c, heard=checks.get(c["en"]), at=library.locate(word, c["en"], s["pos"])[0]) for c in s["coll"]]
        near = {k: [dict(x, all=library.glosses(x)) for x in s[k]] for k in ("syn", "ant")}
        senses.append(dict(s, coll=coll, **near))
    return dict(w, senses=senses, slots=library.slots(word), same=same, family=family, twins=library.twins(word), mixed=library.mixed(word), echo=library.echo(word, accent), also=library.also(word), turn=library.turn(word),
                level=levels[word], state=st["status"], fav=bool(st["fav"]))


def settings_page():
    s = settings.current()
    return {"values": s, "base": settings.base(), "today_only": settings.overridden(),
            "backups": backup.listing(), **estimate.report({}), "folder": str(backup.folder()), "folder_error": backup.problem(), "phone": phone_access()}


def phone_access():
    """设置页上“手机访问”一栏：开着没有，手机上输入什么网址。"""
    if not access.enabled():
        return {"on": False, "urls": [], "error": ""}
    port = PHONE.port()
    return {"on": True, "urls": ["http://%s:%d" % (x, port) for x in access.hosts()] if port else [], "error": PHONE.error}


def search(text):
    """查词：英文按开头找，中文按意思找。意思正好就是这个词的在前，再按常用程度。"""
    words, hits = library.index.words, []
    if text and any("\u4e00" <= c <= "\u9fff" for c in text):
        for w, e in words.items():
            for s in e["senses"]:
                if text in s["zh"]:
                    hits.append((not s["core"], text not in re.split(r"[；，、,;（）()]", s["zh"]), -e["freq"], w, s))
                    break
        return [{"word": w, "pos": s["pos"], "zh": s["zh"]} for *_, w, s in sorted(hits, key=lambda x: x[:4])[:8]]
    hits = [w for w in library.index.order if w.startswith(text)] if text else []
    hits.sort(key=lambda w: w != text)
    return [{"word": w, "pos": words[w]["senses"][0]["pos"], "zh": words[w]["senses"][0]["zh"]} for w in hits[:8]]


def get(path, q):
    if path == "/api/ping":
        return {"app": APP, "root": config.PLACE}
    if path == "/api/home":
        study.refit()
        o = study.overview()
        return {"overview": o, "met": stats.settle_day(o), "settings": settings.current(), "session": study.view(study.active()),
                "brief": stats.brief(), "first": library.index.order[0] if library.index.order else None}
    if path == "/api/today":
        return stats.report()
    if path == "/api/word":
        return word_page(q["w"])
    if path == "/api/combos":
        return library.combos(q["w"], q["part"], q["kind"])
    if path == "/api/table":
        return stats.table()
    if path == "/api/progress":
        return stats.situation()
    if path == "/api/records":
        return stats.records(q["w"])
    if path == "/api/settings":
        return settings_page()
    if path == "/api/screen":
        return study.screen_page()
    if path == "/api/search":
        return search(q["q"].strip().lower())
    if path == "/api/choices":
        return study.choices()
    if path == "/api/past":
        return study.past(q["id"])
    if path == "/api/flash":
        return study.flash()
    raise KeyError(path)


def post(path, b):
    if path == "/api/start":
        return {"session": study.start(b.get("mode", "smart"), bool(b.get("more"))), "overview": study.overview()}
    if path == "/api/drill":        # 薄弱专练、随机抽查；数量和考什么都记下来，下次还是这样
        if b["mode"] not in study.WEAK + ("quiz",):
            raise ValueError("没有这种练习")
        return {"session": study.drill(b["mode"], settings.current()["n_" + b["mode"]], bool(b.get("fresh")))}
    if path == "/api/amount":
        settings.save({k: v for k, v in b.items() if k in settings.AMOUNTS})
        return {}
    if path == "/api/answer":
        if "results" in b:
            r = study.answer_check(b["id"], b["turn"], b["results"], b.get("ms", 0))
        else:
            r = study.answer_typed(b["id"], b["turn"], b["typed"], b.get("ms", 0), b.get("misses", ()))
        if not r["session"]["item"]:
            stats.settle_day()
        return r
    if path == "/api/time":
        return stats.add_time(b["ms"], b.get("stage"))
    if path == "/api/peek":
        return study.peek(b["id"], b["turn"], b.get("sense", ""))
    if path == "/api/slip":
        return study.slip(b["id"], b["turn"])
    if path == "/api/revise":
        return study.revise(b["id"], b["turn"], b["at"], b.get("results"))
    if path == "/api/pick":         # 自选。不给单词就接着上次的做
        return {"session": study.pick(b.get("words"))}
    if path == "/api/later":
        return study.later(b["id"], b["turn"])
    if path == "/api/practice":
        return {"session": study.practice(b["words"])}
    if path == "/api/leave-practice":
        study.leave_practice()
        return {"session": study.view(study.active())}
    if path == "/api/favorite":
        with db.tx():
            for w in b.get("words") or [b["word"]]:
                study.favorite(w, b["on"])
        return {}
    if path == "/api/known":
        with db.tx():
            words = b.get("words") or [b["word"]]
            if b["on"]:
                study.mark_known(words)
            else:
                for w in words:
                    study.unmark_known(w)
        return {"session": study.view(study.active())}
    if path == "/api/known-undo":
        study.undo_known(b["words"])
        return {"session": study.view(study.active())}
    if path == "/api/screen":
        return {"quiz": study.screen_save(b["known"], b["unknown"])}
    if path == "/api/screen-undo":
        study.screen_undo(b["words"])
        return {}
    if path == "/api/screen-answer":
        return study.screen_answer(b["word"], b["choice"])
    if path == "/api/settings":
        settings.save(b["changes"], b.get("today", False))
        return settings_page()
    if path == "/api/phone-access":
        if b.get("off") is True:
            access.turn_off()
            PHONE.stop()
        else:
            access.set_password(b.get("password"))
            PHONE.start()
        return settings_page()
    if path == "/api/estimate":
        return estimate.report(b["changes"], b.get("today", False))
    if path == "/api/audio-check":
        if b["text"] not in library.index.texts or b["accent"] not in audio.TYPE:
            raise ValueError("词库里没有这条搭配")
        db.run("INSERT OR REPLACE INTO audio_check VALUES(?,?,?)", (b["text"], b["accent"], int(bool(b["ok"]))))
        return {}
    if path == "/api/backup":
        return {"name": backup.save(), "backups": backup.listing()}
    if path == "/api/restore":
        return {"safety": backup.restore(b["name"])}
    if path == "/api/clear":
        if b.get("confirm") != "清空":
            raise ValueError("需要输入“清空”确认")
        return {"safety": backup.clear()}
    raise KeyError(path)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _allowed(self):
        """只接受本机地址打开的页面，防止别的网站借浏览器访问这里。"""
        port = self.server.server_address[1]
        return self.headers.get("Host") in ("127.0.0.1:%d" % port, "localhost:%d" % port)

    def _send(self, code, body, kind="application/json; charset=utf-8", cache="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code, data):
        self._send(code, json.dumps(data, ensure_ascii=False).encode())

    def _run(self, action):
        try:
            self._json(200, action())
        except study.Stale as e:
            self._json(409, {"error": str(e)})
        except KeyError as e:
            self._json(404, {"error": "没有找到：%s" % (e.args[0] if e.args else "")})
        except (ValueError, TypeError) as e:
            self._json(400, {"error": str(e)})
        except (BrokenPipeError, ConnectionResetError):
            raise
        except Exception as e:
            traceback.print_exc()
            self._json(500, {"error": "程序出错：%s" % e})

    def do_GET(self):
        if not self._allowed():
            return self._json(403, {"error": "只允许本机访问"})
        url = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(url.query))
        if url.path == "/api/audio":
            file = audio.fetch(q.get("t", ""), q.get("a", "uk"))
            if file is None:
                return self._json(404, {"error": "暂无发音"})
            return self._send(200, file.read_bytes(), audio.KINDS[file.suffix], "max-age=86400")
        if url.path.startswith("/api/"):
            return self._run(lambda: get(url.path, q))
        self._static(url.path)

    do_HEAD = do_GET

    def _static(self, path):
        name = urllib.parse.unquote(path).lstrip("/") or "index.html"
        file = (config.WEB / name).resolve()
        if config.WEB.resolve() not in file.parents or not file.is_file():
            return self._json(404, {"error": "没有这个页面"})
        # Windows 会按注册表猜类型，常被别的软件改掉，网页用到的几种直接写明
        kind = {".js": "text/javascript", ".css": "text/css", ".html": "text/html"}.get(file.suffix) or mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        self._send(200, file.read_bytes(), kind + ("; charset=utf-8" if kind.startswith("text/") else ""), "no-cache")

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        if size > 2_000_000:
            self.close_connection = True
            return self._json(413, {"error": "内容太大"})
        raw = self.rfile.read(size)
        if not self._allowed() or self.headers.get("X-Words") != "1":
            return self._json(403, {"error": "只允许本机页面操作"})
        try:
            body = json.loads(raw or b"{}")
            assert isinstance(body, dict)
        except (ValueError, AssertionError):
            return self._json(400, {"error": "请求格式不对"})
        self._run(lambda: post(urllib.parse.urlsplit(self.path).path, body))


# ---------- 手机 ----------

def phone_get(path, q):
    """手机能看的内容，只有这几样。"""
    if path == "/api/phone":
        return phone.home()
    if path == "/api/word":
        return phone.word(q["w"])
    if path == "/api/part":
        return phone.part(q["id"])
    if path == "/api/words":
        return phone.words()
    raise KeyError(path)


def phone_post(path, b):
    """手机能改的内容：收藏、刷词结果、时长。密码、设置、备份、清空、拼写都不在这里。"""
    if path == "/api/deck":
        return phone.deck(b.get("scope"))
    if path == "/api/remember":
        r = study.phone_answer(b["id"], b["ok"], b.get("ms", 0))
        if r["counted"]:
            stats.settle_day()
        return r
    if path == "/api/favorite":
        study.favorite(b["word"], b["on"])
        return {}
    if path == "/api/time":
        stats.add_time(b["ms"], "phone")
        return {}
    raise KeyError(path)


class PhoneHandler(Handler):
    """给手机用的服务。同一 Wi-Fi 里的设备都能连上，所以除了登录页，每次都要看登录凭证。"""
    timeout = 60
    COOKIE = "words_phone"
    OPEN = {"login.js", "phone.css", "style.css"}
    PAGES = {"phone.js", "dom.js", "sound.js", "word.js"}

    def _allowed(self):
        """只接受局域网里的设备，并且网址要是电脑的地址或 .local 名字，防止别的网站借手机访问。"""
        try:
            if ipaddress.ip_address(self.client_address[0]).is_global:
                return False
            host = urllib.parse.urlsplit("//" + (self.headers.get("Host") or "")).hostname or ""
            if host == "localhost" or host.endswith(".local"):
                return True
            ipaddress.ip_address(host)
            return True
        except ValueError:
            return False

    def _known(self):
        try:
            c = cookies.SimpleCookie(self.headers.get("Cookie") or "").get(self.COOKIE)
        except cookies.CookieError:
            c = None
        return access.valid(c.value if c else "")

    def _send(self, code, body, kind="application/json; charset=utf-8", cache="no-store", cookie=None):
        pack = len(body) > 2000 and not kind.startswith("audio/") and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if pack:
            body = gzip.compress(body, 5)
        self.send_response(code)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", cache), ("X-Content-Type-Options", "nosniff"),
                     ("Referrer-Policy", "no-referrer"),
                     ("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")):
            self.send_header(k, v)
        if pack:
            self.send_header("Content-Encoding", "gzip")
        if cookie:
            self.send_header("Set-Cookie", "%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Lax" % (self.COOKIE, cookie, access.KEEP))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _file(self, name):
        kind = {".js": "text/javascript", ".css": "text/css", ".html": "text/html"}[name[name.rindex("."):]]
        self._send(200, (config.WEB / name).read_bytes(), kind + "; charset=utf-8", "no-cache")

    def do_GET(self):
        if not self._allowed():
            return self._json(403, {"error": "只允许同一 Wi-Fi 里的设备访问"})
        url = urllib.parse.urlsplit(self.path)
        name, known = url.path.lstrip("/"), self._known()
        if name in ("", "index.html"):
            return self._file("phone.html" if known else "login.html")
        if name in self.OPEN:
            return self._file(name)
        if not known:
            return self._json(401, {"error": "请先输入密码"})
        if name in self.PAGES:
            return self._file(name)
        q = dict(urllib.parse.parse_qsl(url.query))
        if url.path == "/api/audio":
            return self._audio(q)
        self._run(lambda: phone_get(url.path, q))

    do_HEAD = do_GET

    def _audio(self, q):
        """iPhone 播放声音要求能只取其中一段。"""
        file = audio.fetch(q.get("t", ""), q.get("a", "uk"))
        if file is None:
            return self._json(404, {"error": "暂无发音"})
        data, kind = file.read_bytes(), audio.KINDS[file.suffix]
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if not m or not any(m.groups()):
            return self._send(200, data, kind, "max-age=86400")
        a, b = m.groups()
        start = int(a) if a else max(0, len(data) - int(b))
        end = min(int(b), len(data) - 1) if a and b else len(data) - 1
        ok = start <= end
        self.send_response(206 if ok else 416)
        self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, len(data)) if ok else "bytes */%d" % len(data))
        body = data[start:end + 1] if ok else b""
        for k, v in (("Content-Type", kind), ("Accept-Ranges", "bytes"), ("Content-Length", str(len(body))), ("Cache-Control", "max-age=86400")):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_POST(self):
        self.close_connection = True          # 有问题的请求不读内容，直接断开
        size = self.headers.get("Content-Length") or "0"
        if not size.isdigit() or int(size) > 100_000 or self.headers.get("Transfer-Encoding"):
            return self._json(413, {"error": "内容太大"})
        path = urllib.parse.urlsplit(self.path).path
        if not self._allowed() or self.headers.get("X-Words") != "1":
            return self._json(403, {"error": "只允许手机页面操作"})
        if path != "/api/login" and not self._known():
            return self._json(401, {"error": "请先输入密码"})
        raw = self.rfile.read(int(size))
        self.close_connection = False
        try:
            body = json.loads(raw or b"{}")
            assert isinstance(body, dict)
        except (ValueError, AssertionError):
            return self._json(400, {"error": "请求格式不对"})
        if path != "/api/login":
            return self._run(lambda: phone_post(path, body))
        try:
            token = access.login(self.client_address[0], body.get("password"))
        except access.Refused as e:
            return self._json(403, {"error": str(e)})
        self._send(200, b"{}", cookie=token)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Windows 上打开这一项，两个程序会占到同一个端口；别的系统要开着，关掉后才能马上重开
    allow_reuse_address = not config.WINDOWS


class QuietServer(Server):

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):       # 手机锁屏、离开 Wi-Fi 时会断开，不用报
            super().handle_error(request, client_address)


class Phone:
    """手机服务的开和关。只有设了密码才开。"""
    def __init__(self):
        self.server, self.error, self.guard, self.ports, self.address = None, "", threading.Lock(), PHONE_PORTS, "0.0.0.0"

    def port(self):
        return self.server.server_address[1] if self.server else None

    def start(self):
        with self.guard:
            if self.server or not access.enabled():
                return
            kept = access.port()                  # 先用上次的端口，手机上存的网址才不会变
            for port in ([kept] if kept in self.ports else []) + [p for p in self.ports if p != kept]:
                try:
                    self.server = QuietServer((self.address, port), PhoneHandler)
                    break
                except OSError:
                    continue
            if not self.server:
                self.error = "没有空闲的端口，手机暂时连不上。关掉别的程序后重新打开试试。"
                return
            self.error = ""
            access.keep_port(self.port())
            threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        with self.guard:
            if self.server:
                self.server.shutdown()
                self.server.server_close()
                self.server = None


PHONE = Phone()


def running(port):
    """这个端口上是不是已经开着同一个程序。"""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open("http://127.0.0.1:%d/api/ping" % port, timeout=1) as r:
            d = json.load(r)
            return d.get("app") == APP and d.get("root") == config.PLACE
    except Exception:
        return False


def follow(server):
    """由 Mac 应用启动时：应用一退出（包括意外退出），输入就断开，这里跟着退出。"""
    try:
        while sys.stdin.buffer.read(1024):
            pass
    finally:
        server.shutdown()


def main():
    for out in (sys.stdout, sys.stderr):         # 命令窗口不认识的字用别的符号代替，不能因此启动不了
        if out is not None:
            out.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="词根拼词")
    ap.add_argument("--port", type=int, help="指定端口，默认从 8765 开始找空闲的")
    ap.add_argument("--open", action="store_true", help="启动后打开浏览器")
    ap.add_argument("--app", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    args.open = args.open or config.PACKED and not args.app      # 打包后双击运行，直接打开浏览器
    ports = [args.port] if args.port else PORTS
    for port in ports:
        if running(port):
            print("已经在运行：http://127.0.0.1:%d" % port)
            if args.open:
                webbrowser.open("http://127.0.0.1:%d" % port)
            return
    server = None
    for port in ports:
        try:
            server = Server(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    if server is None:
        sys.exit("端口 %s 都被占用了，请用 --port 指定别的端口" % "、".join(map(str, ports)))
    count = library.load()
    backup.daily()
    PHONE.start()
    url = "http://127.0.0.1:%d" % server.server_address[1]
    print("词根拼词已启动：%s（%d 个单词）\n关闭这个窗口就会退出，学习记录已随时保存。" % (url, count), flush=True)
    if args.open:
        threading.Timer(0.3, webbrowser.open, [url]).start()
    if args.app:
        threading.Thread(target=follow, args=(server,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        PHONE.stop()
        db.close()


if __name__ == "__main__":
    main()
