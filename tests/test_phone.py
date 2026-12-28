"""手机端的测试：刷单词和电脑复习的配合，手机访问的密码。"""
import http.client
import json
import secrets

from tests.test_app import Base, config, db, library, server, settings, stats, study, backup, tearDownModule  # noqa: F401
from app import access, phone


class PhoneStudy(Base):
    """手机上刷单词，和电脑上的复习配合。"""
    def ready(self, spell=False):
        """学完一轮，再到意思到期的那天。spell 是让拼写也到期，否则拼写都没到期。"""
        settings.save({"new_per_day": 7, "review_cap": 50})
        self.group()
        settings.save({"new_per_day": 0})
        self.days(40)
        day = settings.today()
        db.run("UPDATE cards SET due=? WHERE kind='spell'", (day if spell else day + 9,))
        db.run("UPDATE cards SET due=? WHERE kind='sense'", (day - 1,))
        return sorted(study.due_words(day))

    def senses(self, w):
        return [i for x, i in study.phone_due() if x == w]

    def brush(self, w, ok=True):
        for i in self.senses(w):
            self.assertTrue(study.phone_answer(i, ok)["counted"])

    def test_remembered_is_done(self):
        ws = self.ready()
        self.assertEqual(study.overview()["review_left"], len(ws))
        self.brush(ws[0])
        o = study.overview()
        self.assertEqual((o["review_left"], o["reviewed"], o["review_goal"]), (len(ws) - 1, 1, len(ws)))
        self.assertNotIn(ws[0], self.words(study.start()))
        for w in ws[1:]:
            self.brush(w)
        self.assertEqual(study.phone_due(), [])
        self.assertTrue(stats.settle_day())                  # 只有意思到期，手机上刷完就算完成
        row = next(x for x in stats.report()["stages"] if x["part"] == "phone")
        self.assertEqual((row["n"], row["ok"]), (len(ws), len(ws)))

    def test_only_first_answer_counts(self):
        w = self.ready()[0]
        i = self.senses(w)[0]
        study.phone_answer(i, False)
        card = dict(db.one("SELECT * FROM cards WHERE id=?", (i,)))
        self.assertFalse(study.phone_answer(i, True)["counted"])
        self.assertEqual(dict(db.one("SELECT * FROM cards WHERE id=?", (i,))), card)
        self.assertFalse(study.phone_answer(w + "#spell", True)["counted"])
        with self.assertRaises(ValueError):
            study.phone_answer(i, 1)

    def test_forgotten_is_written_on_computer(self):
        ws = self.ready()
        self.brush(ws[0], False)
        for w in ws[1:]:
            self.brush(w)
        o = study.overview()
        self.assertEqual((o["review_left"], o["reviewed"]), (1, len(ws) - 1))
        self.assertFalse(stats.settle_day())
        path, _ = self.group()
        self.assertEqual([p[:2] for p in path], [("recall", ws[0])])
        self.assertEqual(study.overview()["review_left"], 0)
        self.assertTrue(stats.settle_day())

    def test_spelling_stays_on_computer(self):
        ws = self.ready(spell=True)
        for w in ws:
            self.brush(w)
        self.assertEqual(study.overview()["review_left"], len(ws))
        path, _ = self.group()
        self.assertEqual({p[0] for p in path}, {"recall"})
        self.assertEqual({p[1] for p in path}, set(ws))

    def test_cap_covers_both(self):
        self.ready(spell=True)
        self.asked()
        settings.save({"review_cap": 3})
        mine = list(dict.fromkeys(w for w, _ in study.phone_due()))
        self.assertEqual(len(mine), 3)
        self.brush(mine[0])
        self.assertEqual(len({w for w, _ in study.phone_due()}), 2)      # 不会因为刷了一个就多出一个
        for w in mine[1:]:
            self.brush(w)
        self.assertEqual(study.phone_due(), [])
        settings.save({"new_per_day": 1})
        self.assertEqual(sorted(study._review_words(settings.current(), settings.today())), sorted(mine))

    def test_running_round_follows(self):
        ws = self.ready()
        ses = study.start()
        self.assertEqual(ses["item"]["step"], "check")
        w = ses["item"]["w"]
        self.brush(w)
        with self.assertRaises(study.Stale):
            study.answer_check(ses["id"], ses["turn"], dict.fromkeys(ses["senses"], True))
        ses = study.start()
        self.assertNotEqual(ses["item"]["w"], w)
        self.assertEqual(self.bar(ses, "review")[1:], (1, 0, len(ws), True))
        other = next(x for x in ws if x not in (w, ses["item"]["w"]))
        self.brush(other, False)
        path, end = self.group(ses=study.start())
        self.assertNotIn(w, [p[1] for p in path])
        self.assertEqual([p[:2] for p in path if p[1] == other], [("recall", other)])
        self.assertIsNone(end["item"])
        self.assertTrue(stats.settle_day())

    def test_round_still_on_new_words(self):
        ws = self.ready()
        settings.save({"new_per_day": 2})
        ses = study.start()
        self.assertEqual((ses["new"], ses["part"]), (2, "new"))
        first = self.words(ses, "review")
        self.brush(first[0])
        self.brush(first[1], False)
        path, _ = self.group(ses=study.start())
        self.assertIn(first[0], ws)
        self.assertNotIn(first[0], [p[1] for p in path])
        self.assertEqual([p[0] for p in path if p[1] == first[1]], ["recall"])

    def test_one_of_two_senses(self):
        self.ready()
        day, w = settings.today(), next(w for w in library.index.order if len(library.core_senses(w)) > 1)
        with db.tx():
            study._set_state(w, status="learning")
            for s in library.core_senses(w):
                db.run("INSERT OR REPLACE INTO cards VALUES(?,?,'sense',5,5,?,?,5,1,0)", (s["id"], w, day - 30, day - 35))
            db.run("INSERT OR REPLACE INTO cards VALUES(?,?,'spell',5,5,?,?,5,1,0)", (w + "#spell", w, day + 9, day - 35))
        ids = self.senses(w)
        self.assertGreater(len(ids), 1)
        study.start()
        study.phone_answer(ids[0], False)
        path, ses = [], study.start()
        while ses["item"]:
            if ses["item"]["w"] == w:
                path.append(ses["item"]["step"])
                if ses["item"]["step"] == "check":
                    self.assertEqual(sorted(ses["senses"]), sorted(ids[1:]))
            ses = self.step(ses)["session"]
        self.assertEqual(path, ["check", "recall"])

    def test_preview_matches_computer(self):
        settings.save({"new_per_day": 9})
        first = study.phone_preview()
        self.assertEqual(len(first), 9)
        self.assertIsNone(db.one("SELECT * FROM sessions"))
        self.assertEqual(first, self.words(study.start(), "new"))
        self.assertEqual(study.phone_preview(), first)
        self.group(ses=study.start())
        self.assertEqual(study.phone_preview(), [])
        self.assertEqual(sorted(study.phone_today()), sorted(first))

    def test_decks(self):
        ws = self.ready()
        study.favorite("bulk", True)
        n = {k: v[0] for k, v in phone.home()["count"].items()}
        self.assertEqual((n["due"], n["preview"], n["favs"], n["wrong"]), (len(ws), 0, 1, 0))
        cards = phone.deck("due")["cards"]
        self.assertEqual([c["id"] for c in cards], [i for _, i in study.phone_due()])
        self.brush(ws[0], False)
        self.assertEqual({c["word"] for c in phone.deck("wrong")["cards"]}, {ws[0]})
        self.assertEqual(phone.home()["count"]["wrong"][0], 1)
        with self.assertRaises(ValueError):
            phone.deck("x")

    def test_also_a_verb_form(self):
        w = library.index.words["contract"]
        self.assertIsNone(phone.word("contract")["also"])
        w["also"] = {"w": "bulk", "pos": "v.", "zh": "意思", "form": "过去式", "coll": {"en": "contract it", "zh": "中文"}}
        for x in (phone.word("contract"), phone._card("contract")):
            self.assertEqual((x["also"]["w"], x["also"]["coll"]["at"][0][:2]), ("bulk", [0, 8]))


class FakeSocket:
    AF_INET = SOCK_DGRAM = None

    def __init__(self, name, addresses):
        self.name, self.addresses = name, addresses

    def socket(self, *_):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def connect(self, _):
        if not self.name:
            raise OSError("没有网络")

    def getsockname(self):
        return self.name, 0

    def gethostname(self):
        return "pc"

    def gethostbyname_ex(self, _):
        return "pc", [], self.addresses


class PhoneAccess(Base):
    """手机访问的密码。每次用随机的测试密码。"""
    def setUp(self):
        super().setUp()
        self.old = access.ROUNDS, access.now, server.PHONE.ports, server.PHONE.address
        self.at = 1_000_000.0
        access.ROUNDS, access.now = 1000, lambda: self.at
        server.PHONE.ports, server.PHONE.address = [0], "127.0.0.1"
        access._wrong.clear()
        access._misses.clear()
        self.word = secrets.token_hex(8)

    def tearDown(self):
        server.PHONE.stop()
        access.ROUNDS, access.now, server.PHONE.ports, server.PHONE.address = self.old
        super().tearDown()

    def call(self, method, path, body=None, cookie=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", server.PHONE.port(), timeout=10)
        h = {"X-Words": "1"} if method == "POST" else {}
        if cookie:
            h["Cookie"] = "words_phone=" + cookie
        c.request(method, path, None if body is None else json.dumps(body), {**h, **headers})
        self.reply = c.getresponse()
        data = self.reply.read()
        c.close()
        return self.reply.status, data

    def enter(self):
        self.assertEqual(self.call("POST", "/api/login", {"password": self.word})[0], 200)
        text = self.reply.getheader("Set-Cookie")
        self.assertIn("HttpOnly", text)
        return text.split(";")[0].split("=", 1)[1]

    def open(self):
        server.post("/api/phone-access", {"password": self.word})

    def test_off_until_password(self):
        server.PHONE.start()
        self.assertIsNone(server.PHONE.port())
        self.assertFalse(server.settings_page()["phone"]["on"])
        for bad in ("", "12345", None, 123456, "x" * 101):
            with self.assertRaises(ValueError):
                server.post("/api/phone-access", {"password": bad})
        self.assertIsNone(server.PHONE.port())
        self.open()
        self.assertTrue(server.settings_page()["phone"]["on"])
        file = config.DATA / "phone.json"
        self.assertNotIn(self.word, file.read_text())
        if not config.WINDOWS:                       # Windows 没有这种权限位
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(self.enter(), file.read_text())

    def test_addresses_without_mac_tools(self):
        """Windows 和 Linux 上：只给局域网地址，正在用的网卡排第一，代理软件的地址不算。"""
        old = config.MAC, access.socket
        self.addCleanup(lambda: (setattr(config, "MAC", old[0]), setattr(access, "socket", old[1])))
        config.MAC = False
        for name, all_, want in (("192.168.1.5", ["172.20.0.1", "192.168.1.5"], ["192.168.1.5", "172.20.0.1"]), ("198.18.0.1", ["127.0.1.1", "10.0.0.8"], ["10.0.0.8"]), (None, [], [])):
            access.socket = FakeSocket(name, all_)
            self.assertEqual(access.hosts(), want)
        access.socket = old[1]
        self.assertIsInstance(access.hosts(), list)

    def test_nothing_without_login(self):
        self.open()
        self.assertIn(b"login.js", self.call("GET", "/")[1])
        for p in ("/phone.js", "/word.js", "/api/phone", "/api/words", "/api/word?w=contract", "/api/audio?t=contract", "/api/settings", "/server.py"):
            self.assertEqual(self.call("GET", p)[0], 401, p)
            self.assertEqual(self.call("GET", p, cookie="x")[0], 401, p)
        for p in ("deck", "remember", "favorite", "time", "clear", "phone-access"):
            self.assertEqual(self.call("POST", "/api/" + p, {})[0], 401, p)

    def test_phone_can_only_do_phone_things(self):
        self.open()
        t = self.enter()
        self.assertIn(b"phone.js", self.call("GET", "/", cookie=t)[1])
        for p in ("/phone.js", "/word.js", "/style.css", "/api/phone", "/api/words", "/api/word?w=contract", "/api/part?id=con-", "/api/audio?t=contract&a=uk"):
            self.assertEqual(self.call("GET", p, cookie=t)[0], 200, p)
        for p in ("/api/settings", "/api/home", "/api/table", "/app.js", "/../server.py", "/%2e%2e/data/phone.json", "/data/phone.json"):
            self.assertEqual(self.call("GET", p, cookie=t)[0], 404, p)
        for p in ("clear", "restore", "backup", "settings", "phone-access", "start", "answer", "known"):
            self.assertEqual(self.call("POST", "/api/" + p, {"confirm": "清空", "off": True}, cookie=t)[0], 404, p)
        self.assertTrue(access.enabled())
        self.assertEqual(self.call("POST", "/api/favorite", {"word": "bulk", "on": True}, cookie=t)[0], 200)
        self.assertEqual(self.call("POST", "/api/time", {"ms": 5000}, cookie=t)[0], 200)
        self.assertEqual((stats.times()["ms"], stats.times()["stages"]), (5000, {"phone": 5000}))
        cards = json.loads(self.call("POST", "/api/deck", {"scope": "favs"}, cookie=t)[1])["cards"]
        self.assertEqual(len(cards), len(library.core_senses("bulk")))

    def test_other_sites_refused(self):
        self.open()
        t = self.enter()
        self.assertEqual(self.call("GET", "/api/phone", cookie=t, Host="evil.example")[0], 403)
        self.assertEqual(self.call("GET", "/", Host="evil.example")[0], 403)
        self.assertEqual(self.call("GET", "/api/phone", cookie=t, Host="my-mac.local:8780")[0], 200)
        self.assertEqual(self.call("POST", "/api/favorite", {"word": "bulk", "on": True}, cookie=t, **{"X-Words": "0"})[0], 403)
        self.assertEqual(self.call("POST", "/api/login", None, **{"Content-Length": "-1"})[0], 413)
        self.assertEqual(self.call("POST", "/api/login", None, **{"Content-Length": "9999999"})[0], 413)

    def test_locks_after_five(self):
        self.open()
        for n in range(5):
            s, d = self.call("POST", "/api/login", {"password": "wrong-%d" % n})
            self.assertEqual(s, 403)
        self.assertIn("5 分钟", json.loads(d)["error"])
        self.assertEqual(self.call("POST", "/api/login", {"password": self.word})[0], 403)       # 锁住时对的也不行
        self.at += 299
        self.assertEqual(self.call("POST", "/api/login", {"password": self.word})[0], 403)
        self.at += 2
        self.enter()

    def test_locks_many_addresses(self):
        self.open()
        for n in range(access.CROWD):
            with self.assertRaises(access.Refused):
                access.login("10.0.0.%d" % n, "wrong")
        with self.assertRaises(access.Refused):
            access.login("10.0.1.1", self.word)

    def test_thirty_days(self):
        self.open()
        t = self.enter()
        self.at += 30 * 86400 - 1
        self.assertEqual(self.call("GET", "/api/phone", cookie=t)[0], 200)
        self.at += 2
        self.assertEqual(self.call("GET", "/api/phone", cookie=t)[0], 401)

    def test_change_and_turn_off(self):
        self.open()
        old = self.enter()
        self.word = secrets.token_hex(8)
        self.open()
        self.assertEqual(self.call("GET", "/api/phone", cookie=old)[0], 401)
        t = self.enter()
        self.assertEqual(self.call("GET", "/api/phone", cookie=t)[0], 200)
        backup.save()
        server.post("/api/phone-access", {"off": True})
        self.assertIsNone(server.PHONE.port())
        self.assertFalse(access.enabled() or access.valid(t))
        backup.restore(backup.listing()[0]["name"])
        self.assertFalse(access.enabled())                # 恢复旧备份不会把密码带回来

    def test_part_of_a_sound(self):
        self.open()
        t = self.enter()
        url = "/api/audio?t=contract&a=uk"
        whole = self.call("GET", url, cookie=t)[1]
        self.assertEqual(self.call("GET", url, cookie=t, Range="bytes=0-1"), (206, whole[:2]))
        self.assertEqual(self.reply.getheader("Content-Range"), "bytes 0-1/%d" % len(whole))
        self.assertEqual(self.call("GET", url, cookie=t, Range="bytes=-3"), (206, whole[-3:]))
        self.assertEqual(self.call("GET", url, cookie=t, Range="bytes=999999-")[0], 416)
