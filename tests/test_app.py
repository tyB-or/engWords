"""后端测试。全部在临时目录里运行，不联网，也不碰真实学习记录。

运行：python3 -m unittest tests.test_app tests.test_phone
"""
import datetime as dt
import http.client
import io
import json
import math
import os
import random
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="words-test-"))
os.environ["WORDS_DATA"] = str(TMP)
os.environ["WORDS_LIB"] = str(TMP / "words")
sys.path.insert(0, str(ROOT))

from app import audio, backup, config, db, estimate, fsrs, library, settings, stats, study  # noqa: E402
import server  # noqa: E402

START = dt.datetime(2030, 1, 10, 9, 0)
MP3 = b"ID3" + b"\0" * 600
WAV = b"RIFF" + b"\0" * 4 + b"WAVE" + b"\0" * 600


def tearDownModule():
    audio._pool.shutdown(wait=True)
    db.close()
    shutil.rmtree(TMP, ignore_errors=True)


class Base(unittest.TestCase):
    def setUp(self):
        db.close()
        for d in (config.DATA, config.BACKUP, config.WORDS):
            shutil.rmtree(d, ignore_errors=True)
        config.WORDS.mkdir(parents=True)
        for f in self.files():
            shutil.copy(f, config.WORDS)
        self.clock = START
        self.sounds = {}
        self._now, self._down, self._pre = config.now, audio._download, audio.prefetch
        config.now = lambda: self.clock
        audio._download = lambda text, accent: self.sounds.get(text, MP3)
        audio.prefetch = lambda words, accent: None
        random.seed(3)
        library.load()

    def tearDown(self):
        config.now, audio._download, audio.prefetch = self._now, self._down, self._pre

    def files(self):
        """多数用例只用前两份小词库，数字固定，也跑得快。"""
        return sorted((ROOT / "words").glob("0[12]-*.json"))

    # ----- 工具 -----

    def days(self, n):
        self.clock += dt.timedelta(days=n)

    def step(self, ses, wrong=()):
        """按当前题作答。wrong 里的 (步骤, 单词) 写错；自测写 (check, 词义编号)。"""
        it = ses["item"]
        if it["step"] == "check":
            return study.answer_check(ses["id"], ses["turn"], {i: ("check", i) not in wrong or it["redo"] for i in ses["senses"]}, 1000)
        bad = (it["step"], it["w"]) in wrong and not it["redo"]
        return study.answer_typed(ses["id"], ses["turn"], "zz" if bad else it["w"], 1000)

    def group(self, wrong=(), ses=None):
        """学完一轮，返回（走过的（步骤, 单词, 是否错词重练），最后的状态）。"""
        ses, path = ses or study.start(), []
        self.assertIsNotNone(ses)
        while ses["item"]:
            path.append((ses["item"]["step"], ses["item"]["w"], ses["item"]["redo"]))
            ses = self.step(ses, wrong)["session"]
            self.assertLess(len(path), 800)
        return path, ses

    def words(self, ses, part=None):
        s = next(x for x in map(study._load, study.SLOTS) if x and x["id"] == ses["id"])
        return s[part] if part else s["new"] + s["review"]

    def everything(self, wrong=()):
        """学完今天的全部内容，返回每一轮的（新词，复习的词）。"""
        out = []
        while True:
            ses = study.start()
            if ses is None:
                return out
            out.append((self.words(ses, "new"), self.words(ses, "review")))
            self.group(wrong, ses)

    def asked(self):
        """当作学过的单词昨天都考过一遍，今天只按排期来。"""
        for w in study.learned_words():
            db.run("INSERT INTO log(ts,day,word,mode,step,ok,first,ms) VALUES(0,?,?,'review','check',1,0,0)", (settings.today() - 1, w))

    def until(self, step, ses=None):
        ses = ses or study.start()
        while ses["item"]["step"] != step:
            ses = self.step(ses)["session"]
        return ses

    def bar(self, ses, name):
        x = next(x for x in ses["track"] if x["name"] == name)
        return round(x["done"] * 100), x["ok"], x["bad"], x["of"], x["now"]

    def cards(self, word):
        return {r["id"]: dict(r) for r in db.rows("SELECT * FROM cards WHERE word=?", (word,))}


class Fsrs(unittest.TestCase):
    """和官方 py-fsrs 的公式对照（这里另写一份，照官方源码的写法）。"""

    def official(self, s, d, days, rating):
        p = fsrs.W
        decay = -p[20]
        factor = 0.9 ** (1 / decay) - 1
        r = (1 + factor * days / s) ** decay
        if rating == 1:
            ns = min(p[11] * d ** -p[12] * ((s + 1) ** p[13] - 1) * math.e ** ((1 - r) * p[14]), s / math.e ** (p[17] * p[18]))
        else:
            ns = s * (1 + math.e ** p[8] * (11 - d) * s ** -p[9] * (math.e ** ((1 - r) * p[10]) - 1)
                      * (p[15] if rating == 2 else 1) * (p[16] if rating == 4 else 1))
        easy = p[4] - math.e ** (p[5] * 3) + 1
        nd = p[7] * easy + (1 - p[7]) * (d + (10 - d) * -(p[6] * (rating - 3)) / 9)
        return max(ns, .001), min(max(nd, 1), 10)

    def test_same_as_official(self):
        for s in (.212, 2.3065, 15, 300):
            for d in (1, 5.3, 10):
                for days in (1, 3, 40):
                    for rating in (1, 2, 3, 4):
                        for a, b in zip(fsrs.update(s, d, days, rating), self.official(s, d, days, rating)):
                            self.assertAlmostEqual(a, b, places=9)

    def test_first_and_interval(self):
        self.assertEqual([fsrs.interval(fsrs.first(r)[0], .9) for r in (1, 2, 3, 4)], [1, 1, 2, 8])
        self.assertAlmostEqual(fsrs.retrievability(10, 10), .9)
        self.assertGreater(fsrs.interval(30, .8), fsrs.interval(30, .9))
        self.assertEqual(fsrs.interval(10 ** 9, .9), 36500)


class Library(Base):
    def test_word_is_found_in_collocations(self):
        cut = lambda w, en, pos="": [(en[a:b], en[t:b], note) for a, b, t, note in library.locate(w, en, pos)[0]]
        self.assertEqual(cut("contract", "Sign a contract"), [("contract", "", "")])
        self.assertEqual(cut("contract", "be contracted to", "v."), [("contracted", "ed", "")])
        self.assertEqual(cut("tilt", "tilting tilt", "v."), [("tilting", "ing", ""), ("tilt", "", "")])
        self.assertEqual(cut("tilt", "to the hilt"), [])
        forms = library._inflected
        self.assertTrue({"tries", "tried"} <= forms("try") and "judging" in forms("judge") and "stopped" in forms("stop"))

    def test_counts_and_joined_forms(self):
        self.assertEqual(len(library.index.words), 28)
        for w, e in library.index.words.items():
            if e["kind"] == "split":
                self.assertEqual("".join(p["form"] for p in e["parts"]), w)
            else:
                self.assertEqual(e["parts"], [])
            self.assertTrue(1 <= len(library.core_senses(w)) <= library.MAX_CORE)

    def test_options_are_real_words(self):
        for w in library.index.order:
            for s in library.slots(w):
                for o in s["options"]:
                    self.assertIn(o["word"], library.index.words)

    def test_base_word_shows_part_of_speech(self):
        base = next(s for s in library.slots("bulky") if s["kind"] == "base")
        self.assertEqual(base["pos"], ["n.", "n."])
        self.assertEqual(base["meanings"], ["体积、大块", "大部分"])     # 差别大的意思分开写
        self.assertTrue(all(not s.get("pos") for s in library.slots("contract")))

    def test_part_spelled_like_a_word_is_noted(self):
        root = next(s for s in library.slots("contract") if s["part"] == "tract")
        self.assertEqual((root["homo"]["form"], root["homo"]["near"]), ("tract", False))
        self.assertEqual([x["pos"] for x in root["homo"]["senses"]], ["n."])
        self.assertIn("小册子", root["homo"]["senses"][0]["zh"])     # 写全部意思，不只第一个
        self.assertIsNone(next(s for s in library.slots("bulky") if s["kind"] == "base")["homo"])
        self.assertIn("contract", library.twins("tract")[0]["words"])

    def test_whole_word_has_no_slots(self):
        self.assertEqual(library.slots("bulk"), [])
        self.assertNotIn("bulk", [r["main"] for r in stats.table()["columns"]["root"]])
        self.assertEqual([d["word"] for d in library.related("bulk")[1]], ["bulky"])

    def test_turning_goes_from_the_last_part(self):
        ix = library.index
        self.assertEqual(sorted(ix.line), sorted(ix.order))            # 每个词都翻得到，只出现一次
        self.assertIsNone(library.turn(ix.line[0])["prev"])
        self.assertIsNone(library.turn(ix.line[-1])["next"])
        for a, b in zip(ix.line, ix.line[1:]):
            self.assertEqual((library.turn(a)["next"], library.turn(b)["prev"]), (b, a))
        done, last = set(), None
        for name in ix.line:                                           # 前面不动的部分相同的词连在一起
            stem = library._stem(ix, name)
            if stem != last:
                self.assertNotIn(stem, done)
                self.assertEqual(library.turn(name)["n"], 1)
                done.add(stem)
            last = stem
        whole = [ix.words[w]["kind"] == "whole" for w in ix.line]
        self.assertEqual(whole, sorted(whole))                         # 整词排在最后
        self.assertIn("turn", server.word_page("contract"))

    def test_family_table(self):
        rows = {d["word"]: d for d in library.family("contract")}
        self.assertTrue(rows["contract"]["self"])
        sense = {s["id"]: s["zh"] for s in library.get("contract")["senses"]}
        self.assertIn("合同", sense[rows["contractor"]["sense"]])        # 派生词跟着对应的词义
        self.assertIn("收缩", sense[rows["contraction"]["sense"]])
        self.assertTrue(all(s["pos"] and s["zh"] for d in rows.values() for s in d["senses"]))
        self.assertFalse(any(rows.get(x["word"]) for x in library.related("contract")[0]))    # 同根词里不重复
        for w in library.index.order:
            fam = library.family(w)
            self.assertEqual(sum(d["self"] for d in fam), 1 if fam else 0)
            self.assertTrue(all(d["known"] == (d["word"] in library.index.words) for d in fam))

    def test_update_keeps_records(self):
        self.group()
        before = [tuple(r) for r in db.rows("SELECT * FROM cards ORDER BY id")]
        log = db.value("SELECT COUNT(*) FROM log")
        f = config.WORDS / "01-第一批.json"
        d = json.loads(f.read_text("utf-8"))
        word = db.value("SELECT word FROM state WHERE status='learning'")
        e = next(w for w in d["words"] if w["word"] == word)
        e["senses"][0]["zh"] = "改过的意思"
        extra = dict(e["senses"][0], id=word + "#x9", core=True)
        core = [s for s in e["senses"] if s["core"]]
        if len(core) == library.MAX_CORE:
            core[-1]["core"] = False
        e["senses"].append(extra)
        f.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
        library.load()
        self.assertEqual(library.get(word)["senses"][0]["zh"], "改过的意思")
        after = [tuple(r) for r in db.rows("SELECT * FROM cards ORDER BY id")]
        self.assertTrue(set(before) <= set(after))
        self.assertEqual({r[0] for r in set(after) - set(before)}, {word + "#x9"})
        self.assertEqual(db.value("SELECT COUNT(*) FROM log"), log)
        # 新加的意思还没考过，没有难度：单词情况和各项记录照样能打开
        row = next(x for x in stats.situation()["words"] if x["word"] == word)
        self.assertEqual((row["d"], row["due"]), (round(max(r[4] for r in before if r[1] == word), 1), 0))
        new = [i for i in stats.records(word)["items"] if i["reps"] == 0]
        self.assertEqual([(i["d"], i["due"]) for i in new], [(None, 0)])

    def test_bad_library_is_refused(self):
        f = config.WORDS / "01-第一批.json"
        d = json.loads(f.read_text("utf-8"))
        d["words"][0]["parts"][0]["form"] = "xx"
        f.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
        with self.assertRaises(library.BadLibrary):
            library.load()
        self.assertEqual(db.value("SELECT COUNT(*) FROM words"), 28)

    def test_memo(self):
        """词根助记和串记：意思和部件都标对，合起来每个词性都讲到，不太长。没有部件的只有串记。"""
        w = library.index.words["contract"]
        self.assertIn("(tract)", w["memo"])
        self.assertNotIn("(", w["chain"])
        for memo in ("拉到一起(con)签[n1|合同]，钱包[v1|收缩]", "拉(tract)到一起(con)签[n1|合同]", "拉(tract)到一起(con)签[n9|合同]，[v1|收缩]",
                     "拉(tract)到一起(con)签[n1|合同，钱包[v1|收缩]", "拉(tract)到一起(con)签[n1|合同]，[v1|收缩]" + "很长" * 20):
            with self.assertRaises(library.BadLibrary):
                library._check_memo(dict(w, memo=memo, chain=None), "")
        good = "拉(tract)到一起(con)，就是[v1|收缩]"
        for memo, chain in ((good, None), (good, "[v1|收缩]"), (good, "[n9|合同]"), (good, "[n1|合同](con)"), (good, "[n1|合同]" + "很长" * 20), ("就是[v1|收缩]", "[n1|合同]")):
            with self.assertRaises(library.BadLibrary):
                library._check_memo(dict(w, memo=memo, chain=chain), "")
        library._check_memo(dict(w, memo=good, chain="签[n1|合同]"), "")
        whole = next(x for x in library.index.words.values() if not x.get("parts"))
        with self.assertRaises(library.BadLibrary):             # 没有部件，不能有词根助记
            library._check_memo(dict(whole, memo="就是[%s|这个]" % whole["senses"][0]["id"].split("#")[1]), "")

    def test_every_word_with_several_meanings_has_a_chain(self):
        """一个单词有两个以上的意思（分号隔开，或分属两个词性），就要有串记。"""
        missing = [w["word"] for w in library.index.words.values() if not w.get("chain") and len([x for s in w["senses"] for x in re.sub("（[^（）]*）", "", s["zh"]).split("；")]) > 1]
        self.assertEqual(missing, [])

    def test_also_a_verb_form(self):
        """“也是”要写全：动词在词库里，搭配里有这个单词。写错的词库不导入。"""
        f = config.WORDS / "01-第一批.json"
        d = json.loads(f.read_text("utf-8"))
        a, b = d["words"][0], d["words"][1]["word"]
        good = {"w": b, "pos": "v.", "zh": "意思", "form": "过去式", "coll": {"en": "be %s now" % a["word"], "zh": "中文"}}
        for bad in ({"w": "nosuchword"}, {"form": ""}, {"coll": {"en": "nothing here", "zh": "中文"}}):
            a["also"] = dict(good, **bad)
            f.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
            with self.assertRaises(library.BadLibrary):
                library.load()
        cards = db.value("SELECT COUNT(*) FROM cards")
        a["also"] = good
        f.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
        library.load()
        got = server.word_page(a["word"])["also"]
        self.assertEqual((got["w"], got["coll"]["at"][0][:2]), (b, [3, 3 + len(a["word"])]))
        self.assertIsNone(server.word_page(b)["also"])
        self.assertEqual(db.value("SELECT COUNT(*) FROM cards"), cards)         # 不另外考


class NewWords(Base):
    def test_order_of_steps(self):
        settings.save({"new_per_day": 10})
        path, end = self.group()
        steps = [p[0] for p in path]
        n = steps.index("spell")
        self.assertTrue(2 <= n <= 7)
        self.assertEqual(steps[:2 * n], ["follow"] * n + ["spell"] * n)       # 一组跟写完就拼写
        self.assertEqual([p[1] for p in path[:n]], [p[1] for p in path[n:2 * n]])
        self.assertEqual(steps[-30:], ["dictate"] * 10 + ["recall"] * 10 + ["check"] * 10)     # 全部新词一起听写、默写、辨义
        self.assertEqual(len(path), 50)
        for w in {p[1] for p in path}:
            self.assertEqual(set(self.cards(w)), set(library.card_ids(w)))
            self.assertEqual(study.state_of(w)["status"], "learning")
        self.assertEqual((end["answered"], end["total"]), (50, 50))

    def test_progress_and_groups(self):
        settings.save({"new_per_day": 10})
        ses = study.start()
        self.assertEqual((ses["new"], ses["review"], ses["total"]), (10, 0, 50))
        ses = self.step(ses)["session"]
        self.assertEqual((ses["item"]["g"], ses["answered"], ses["total"]), (1, 1, 50))

    def test_groups_by_number_only(self):
        settings.save({"new_per_day": 20})
        ses = study.start()
        s = study._load("main")
        self.assertEqual([len(g) for g in s["groups"]], [7, 7, 6])
        # 旧版按词根分的组：正在学的一组补满，后面的重新按 7 个分
        w = s["new"]
        s["groups"], s["plan"] = [w[:4], w[4:9], w[9:]], [20, 50]
        s["queue"] = study._learn(s["groups"])
        study._save(s)
        ses = self.step(study.view(study._load("main")))["session"]
        s = study._load("main"); s["plan"] = [20, 50]; study._save(s)
        ses = study.start()
        s = study._load("main")
        self.assertEqual(([len(g) for g in s["groups"]], len(set(s["new"])), len(s["queue"])), ([7, 7, 6], 20, 39))
        path, end = self.group(ses=ses)
        self.assertEqual([p[0] for p in path[:13]], ["follow"] * 6 + ["spell"] * 7)

    def test_wrong_words_are_learned_again_before_next_step(self):
        settings.save({"new_per_day": 7})
        w = study.start()["item"]["w"]
        path, end = self.group({("dictate", w), ("recall", w)})
        self.assertEqual([(s, r) for s, x, r in path if x == w],
                         [("follow", False), ("spell", False), ("dictate", False), ("follow", True), ("spell", True),
                          ("recall", False), ("follow", True), ("spell", True), ("check", False)])
        again = path.index(("follow", w, True))
        self.assertTrue(all(p[0] == "recall" for p in path[again + 2:again + 9]))
        c = self.cards(w)
        self.assertEqual(c[w + "#spell"]["ivl"], 1)
        self.assertTrue(all(v["ivl"] == 2 for k, v in c.items() if k != w + "#spell"))
        self.assertEqual([(x["word"], x["steps"]) for x in stats.report()["words"]], [(w, ["dictate", "recall"])])

    def test_wrong_spelling_repeats_until_right(self):
        ses = self.until("spell")
        w = ses["item"]["w"]
        study.answer_typed(ses["id"], ses["turn"], "zz")
        seen, ses = [], study.start()
        while ses["item"]["step"] != "dictate" and len(seen) < 100:
            it = ses["item"]
            if it["redo"]:
                seen.append((it["step"], it["w"]))
            bad = it["redo"] and it["step"] == "spell" and len(seen) == 2       # 重练时又错一次
            ses = (study.answer_typed(ses["id"], ses["turn"], "zz") if bad else self.step(ses))["session"]
        self.assertEqual(seen, [("follow", w), ("spell", w)] * 2)
        self.group(ses=ses)
        self.assertEqual(self.cards(w)[w + "#spell"]["ivl"], 2)                 # 照着学时写错，不影响评分

    def test_ratings(self):
        settings.save({"new_per_day": 7})
        a, b, c = self.words(study.start())[:3]
        self.group({("dictate", a), ("recall", b)})
        s = lambda w: self.cards(w)[w + "#spell"]["s"]
        self.assertEqual([s(a), s(b), s(c)], [fsrs.first(r)[0] for r in (fsrs.HARD, fsrs.AGAIN, fsrs.GOOD)])

    def test_peeking_counts_as_wrong(self):
        settings.save({"new_per_day": 2})
        ses = self.until("spell")
        study.peek(ses["id"], ses["turn"])                      # 拼写看提示不算
        ses = self.until("dictate", study.start())
        a = ses["item"]["w"]
        study.peek(ses["id"], ses["turn"])
        ses = study.later(ses["id"], ses["turn"])["session"]    # 看完再跳过，回来仍算看过
        self.assertEqual(ses["peeked"], [])
        ses = self.step(ses)["session"]
        self.assertEqual((ses["item"]["w"], ses["peeked"]), (a, [""]))
        r = self.step(ses)
        self.assertEqual((r["result"]["ok"], r["result"]["peeked"]), (True, True))
        with self.assertRaises(study.Stale):
            study.slip(r["session"]["id"], r["session"]["turn"])
        self.assertEqual((r["session"]["item"]["w"], r["session"]["item"]["redo"]), (a, True))
        ses = self.until("recall", r["session"])
        b = ses["item"]["w"]
        study.peek(ses["id"], ses["turn"])
        self.group(ses=ses)
        self.assertEqual(self.cards(b)[b + "#spell"]["s"], fsrs.first(fsrs.AGAIN)[0])

    def test_follow_must_be_right(self):
        ses = study.start()
        r = study.answer_typed(ses["id"], ses["turn"], "no")
        self.assertTrue(r["stay"])
        self.assertEqual(r["session"]["turn"], ses["turn"])
        self.assertEqual(db.value("SELECT COUNT(*) FROM log"), 0)

    def test_names_the_wrong_part(self):
        wrong = lambda w, typed: [p["form"] for p in study.judge(w, typed)["parts"] if not p["ok"]]
        r = study.judge("attract", "adtract")
        self.assertEqual([p["ok"] for p in r["parts"]], [False, True])
        self.assertEqual(r["parts"][0]["hint"], "ad- 在 t 前写成 at-")
        self.assertTrue(study.judge("attract", " ATTract")["ok"])
        self.assertEqual(wrong("inspector", "inspecter"), ["or"])
        self.assertEqual(wrong("contract", "contrat"), ["tract"])
        self.assertEqual(wrong("contract", "xcontract"), ["con"])
        self.assertEqual(len(wrong("contract", "")), 2)
        self.assertEqual([x["ok"] for x in study.judge("tilt", "telt")["letters"]], [True, False, True, True])
        self.assertFalse(all(x["ok"] for x in study.judge("tilt", "tiltt")["letters"]))

    def test_slip_takes_the_answer_back(self):
        settings.save({"new_per_day": 7})
        ses = self.until("recall")
        w = ses["item"]["w"]
        r = self.step(ses, {("recall", w)})
        self.assertFalse(r["result"]["ok"])
        self.assertEqual(self.cards(w)[w + "#spell"]["ivl"], 1)
        ses = study.slip(r["session"]["id"], r["session"]["turn"])["session"]
        self.assertEqual(self.cards(w)[w + "#spell"]["ivl"], 2)
        self.assertEqual(db.value("SELECT COUNT(*) FROM log WHERE ok=0"), 0)
        self.assertEqual(db.value("SELECT COUNT(*) FROM part_log WHERE ok=0"), 0)
        self.assertEqual(db.value("SELECT COUNT(*) FROM log WHERE slip=1"), 1)
        self.assertNotIn(w, study._load("main")["redo"])
        with self.assertRaises(study.Stale):
            study.slip(ses["id"], ses["turn"])
        r = study.answer_typed(ses["id"], ses["turn"], "")          # 想不起来不能算打错
        with self.assertRaises(study.Stale):
            study.slip(r["session"]["id"], r["session"]["turn"])

    def test_wrong_letters_are_kept(self):
        ses = self.until("dictate")
        w, turn = ses["item"]["w"], ses["turn"]
        other = "z" if w[1] != "z" else "y"
        # 听写时第二个字母写错过，改对了也算没写对，并记下这个字母
        r = study.answer_typed(ses["id"], turn, w, 1000, [[1, other], [99, "x"], [0, w[0]]])
        self.assertTrue(r["result"]["ok"])
        self.assertEqual(r["result"]["misses"], [[1, w[1], other]])
        self.assertFalse(r["result"]["letters"][1]["ok"])
        self.assertEqual(db.value("SELECT ok FROM log ORDER BY id DESC LIMIT 1"), 0)
        row = next(x for x in stats.situation()["words"] if x["word"] == w)
        self.assertEqual(row["miss"], 1)
        self.assertEqual(stats.records(w)["write"], [{"step": "dictate", "n": 1, "wrong": 1, "letters": [[1, w[1], other, 1]]}])
        study.slip(ses["id"], turn + 1)          # 手误：字母也一起撤回
        self.assertEqual(db.value("SELECT COUNT(*) FROM letter_log"), 0)
        self.assertNotIn("miss", next(x for x in stats.situation()["words"] if x["word"] == w))

    def test_old_answers_fill_wrong_letters(self):
        db.run("INSERT INTO log(ts,day,word,mode,step,ok,first,answer,ms) VALUES(0,1,'contract','new','recall',0,1,'contrect',1)")
        db.run("DROP TABLE letter_log")
        db.prepare(db.connect())
        self.assertEqual([tuple(r)[1:] for r in db.rows("SELECT * FROM letter_log")], [(5, "a", "e")])

    def test_hyphens_are_not_mistakes(self):
        self.assertEqual(study.wrong_letters("by-pass", "bypess"), [[4, "a", "e"]])
        self.assertEqual(study.wrong_letters("by-pass", "bypass"), [])
        self.assertEqual(study.wrong_letters("caf\u00e9", "cafa"), [[3, "\u00e9", "a"]])
        self.assertEqual(study.wrong_letters("commit", "comit"), [[3, "m", ""]])

    def test_progress_right_after_answer(self):
        """答完返回的进度还停在刚才这一批，最后一个词也算上，不先跳到下一批或下一环节。"""
        settings.save({"new_per_day": 5})
        ses, last = self.until("dictate"), {}
        while ses["item"]["step"] == "dictate" and not ses["item"]["redo"]:
            w = ses["item"]["w"]
            last = self.step(ses, {("dictate", w)} if ses["track"][1]["bad"] == 0 else ())
            ses = last["session"]
        self.assertEqual((self.bar(last, "dictate"), self.bar(ses, "dictate")), ((80, 4, 1, 5, True), (80, 0, 0, 1, True)))
        ses = self.until("spell", ses)                                          # 重练先跟写，再拼写
        last = study.answer_typed(ses["id"], ses["turn"], "zz")                 # 只剩一个词，重练又错
        self.assertEqual((self.bar(last, "dictate"), self.bar(last["session"], "dictate")), ((80, 0, 1, 1, True), (80, 0, 0, 1, True)))
        last = self.step(self.until("spell", last["session"]))
        self.assertEqual((self.bar(last, "dictate"), self.bar(last["session"], "recall")), ((100, 1, 0, 1, True), (0, 0, 0, 5, True)))
        ses = self.until("check", last["session"])
        while ses["item"] and ses["item"]["step"] == "check":
            last = self.step(ses)
            ses = last["session"]
        self.assertEqual(self.bar(last, "check"), (100, 5, 0, 5, True))

    def test_progress_in_segments(self):
        """进度条只算过关的词，只进不退；三个数字只算手上这一批，重练时单词数是错词数。"""
        settings.save({"new_per_day": 10})
        ses = study.start()
        self.assertEqual([x["name"] for x in ses["track"]], ["learn", "dictate", "recall", "check", "review"])
        self.assertEqual(self.bar(ses, "learn"), (0, 0, 0, 10, True))
        self.assertEqual(self.bar(ses, "check"), (0, 0, 0, 10, False))
        first = ses["item"]["w"]
        ses = study.answer_typed(ses["id"], ses["turn"], first, 1, [[0, "9"]])["session"]
        self.assertEqual(self.bar(ses, "learn"), (0, 0, 1, 10, True))           # 跟写写错也算错
        ses = self.until("spell", ses)
        ses = self.step(ses)["session"]                                         # 这个词跟写时错过，拼写对了也要重练
        self.assertEqual(self.bar(ses, "learn"), (0, 0, 1, 10, True))
        ses = self.step(ses)["session"]
        self.assertEqual(self.bar(ses, "learn"), (10, 1, 1, 10, True))
        while not ses["item"]["redo"]:
            ses = self.step(ses)["session"]
        self.assertEqual((ses["item"]["w"], self.bar(ses, "learn")), (first, (90, 0, 0, 1, True)))
        ses = self.until("dictate", ses)
        self.assertEqual((self.bar(ses, "learn"), self.bar(ses, "dictate")), ((100, 10, 1, 10, False), (0, 0, 0, 10, True)))
        bad = [i["w"] for i in study._load("main")["queue"]][:6]
        for _ in range(9):
            ses = self.step(ses, {("dictate", w) for w in bad})["session"]
        self.assertEqual(self.bar(ses, "dictate"), (30, 3, 6, 10, True))
        ses, seen = self.step(ses)["session"], []
        while ses["item"]["redo"]:                                              # 重练时又错一个，再来一遍
            it, wrong = ses["item"], len(seen) == 7
            seen.append(self.bar(ses, "dictate"))
            ses = (study.answer_typed(ses["id"], ses["turn"], "zz") if wrong else self.step(ses))["session"]
        self.assertEqual(len(seen), 14)
        self.assertEqual(seen[0], (40, 0, 0, 6, True))
        self.assertEqual(seen[8][1:4], (1, 1, 6))
        self.assertEqual(seen[12], (90, 0, 0, 1, True))
        self.assertEqual([x[0] for x in seen], sorted(x[0] for x in seen))
        self.assertEqual(self.bar(ses, "dictate"), (100, 10, 6, 10, False))

    def test_round_follows_new_per_day(self):
        settings.save({"new_per_day": 20})
        ses = study.start()
        first = self.words(ses)[:3]
        for w in first:
            ses = self.step(ses)["session"]
        settings.save({"new_per_day": 10})              # 减少：没开始的词去掉，写过的留着
        ses = study.start()
        self.assertEqual((ses["new"], self.bar(ses, "learn")), (10, (0, 0, 0, 10, True)))
        settings.save({"new_per_day": 15})              # 增加：补上新词
        ses = study.start()
        s = study._load("main")
        self.assertEqual((ses["new"], len(set(s["new"])), len(s["queue"])), (15, 15, 27))
        self.assertTrue(set(first) <= set(s["new"]))
        self.assertEqual(self.bar(ses, "learn")[3], 15)
        settings.save({"new_per_day": 1})               # 比写过的还少：只留写过的
        ses = study.start()
        self.assertEqual((ses["new"], ses["item"]["step"], self.bar(ses, "learn")), (3, "spell", (0, 0, 0, 3, True)))
        ses = self.until("dictate", ses)
        settings.save({"new_per_day": 12})              # 已经在听写：这一轮不变，差的算到下一轮
        self.assertEqual(study.start()["new"], 3)
        self.group(ses=study.start())
        self.assertEqual(study.start()["new"], 9)

    def test_no_new_words_wanted(self):
        study.start()
        settings.save({"new_per_day": 0})
        self.assertIsNone(study.start())

    def test_no_stop_until_the_day_is_done(self):
        home = lambda: server.get("/api/home", {})["met"]
        ses = study.start()
        self.assertFalse(home())
        w = ses["item"]["w"]
        ses = study.answer_typed(ses["id"], ses["turn"], w, 2000, [[0, "9"]])["session"]
        ses = self.until("dictate", ses)
        d = ses["item"]["w"]
        while ses["item"]:                          # 阶段之间不停，每次作答后都直接是下一题
            self.assertFalse(home())
            ses = self.step(ses, {("dictate", d)})["session"]
            self.assertNotIn("pause", ses)
            self.assertNotIn("summary", ses)
        self.assertTrue(home())
        self.assertIsNone(study.start())
        t = server.get("/api/today", {})
        n = t["new"]
        self.assertTrue(t["met"] and n)
        self.assertEqual(t["more"], study.overview()["unlearned"] > 0)
        rows = {(x["part"], x["step"]): (x["n"], x["ok"], x["letters"]) for x in t["stages"]}
        self.assertEqual(rows[("new", "follow")], (n, n - 1, 1))
        self.assertEqual(rows[("new", "spell")], (n, n, 0))
        self.assertEqual(rows[("new", "dictate")][:2], (n, n - 1))
        self.assertEqual(rows[("new", "recall")], (n, n, 0))
        self.assertEqual((rows[("redo", "follow")][0], rows[("redo", "spell")][0]), (2, 2))       # 跟写错的和听写错的
        self.assertEqual([(x["word"], x["steps"]) for x in t["words"]], [(d, ["dictate"])])
        self.assertTrue(t["words"][0]["letters"])

    def test_goal_after_it_is_met(self):
        settings.save({"new_per_day": 5})
        home = lambda: server.get("/api/home", {})["met"]
        self.everything()
        self.assertTrue(home())
        n = sum(x["n"] for x in stats.report()["stages"])
        ses = study.start("smart", True)            # 再来一轮，不影响今天已经完成
        ses = self.step(ses)["session"]
        self.assertTrue(home())
        self.assertGreater(sum(x["n"] for x in stats.report()["stages"]), n)
        self.group(ses=ses)
        settings.save({"new_per_day": 28})          # 调高数量，又有没学的
        self.assertFalse(home())
        self.assertTrue(db.value("SELECT done FROM days WHERE day=?", (settings.today(),)))
        self.days(1)
        self.assertFalse(home())
        self.assertEqual((stats.report()["stages"], stats.report()["words"]), ([], []))

    def known(self, words):
        server.post("/api/known", {"words": words, "on": True})
        return study.view(study.active())

    def test_known_words_are_replaced(self):
        settings.save({"new_per_day": 9})
        ses = study.start()
        old = study._load("main")["new"]
        ses = self.known(old[:3])                       # 还没开始写
        now = study._load("main")
        self.assertEqual((len(now["new"]), len(set(now["new"])), len(now["groups"][0])), (9, 9, 7))
        self.assertFalse(set(old[:3]) & set(now["new"]))
        for _ in range(8):
            ses = self.step(ses)["session"]
        self.assertEqual(ses["item"]["step"], "spell")  # 拼写到一半：补的词排到后面
        ses = self.known([ses["item"]["w"]])
        now = study._load("main")
        self.assertEqual((len(now["new"]), ses["item"]["step"]), (9, "spell"))
        while ses["item"]["step"] != "dictate":
            ses = self.step(ses)["session"]
        w = ses["item"]["w"]
        ses = self.known([w])                           # 已经到听写，不补
        self.assertEqual(ses["new"], 8)
        study.undo_known([w])                           # 撤销后名额也还回来
        self.assertEqual((study._passed(settings.today()), study.start()["new"]), (set(), 9))

    def test_known_after_learning_brings_no_more(self):
        """听写以后标为已掌握：不补，也不会做完又多出一小轮；当天算完成。"""
        settings.save({"new_per_day": 6})
        ses = study.start()
        for step in ("dictate", "recall", "check"):
            ses = self.until(step, ses)
            ses = self.known([ses["item"]["w"]])
        self.assertEqual(ses["new"], 3)
        self.group(ses=ses)
        o = study.overview()
        self.assertEqual((o["new_left"], o["new_done"]), (0, 4))        # 默写过以后才标的算学过
        self.assertIsNone(study.start())
        self.assertTrue(stats.settle_day())
        study.mark_known(study.phone_today()[:1])
        study.mark_known(study._unlearned()[:2])                        # 当天学完以后再标，也不补
        self.assertIsNone(study.start())
        self.assertEqual(study.start(more=True)["new"], 6)              # 想多学，自己再来一轮
        db.run("DELETE FROM sessions WHERE kind='main'")
        self.days(1)
        self.assertEqual(study.overview()["new_left"], 6)

    def test_known_last_word_and_redo(self):
        settings.save({"new_per_day": 2})
        ses = self.known(study._load("main")["new"] if study.start() else [])      # 整轮都标掉
        self.assertEqual((ses["new"], ses["item"]["step"]), (2, "follow"))
        while ses["item"]["step"] != "spell":
            ses = self.step(ses)["session"]
        bad = ses["item"]["w"]
        ses = study.answer_typed(ses["id"], ses["turn"], "zzz")["session"]
        while not ses["item"]["redo"]:
            ses = self.step(ses)["session"]
        other = next(w for w in study._load("main")["new"] if w != bad)
        ses = self.known([other])                       # 重练错词时：重练完接着学补的词
        self.assertEqual((ses["new"], ses["item"]["w"], ses["item"]["redo"]), (2, bad, True))
        seen = []
        while ses["item"]["step"] != "dictate":
            seen.append((ses["item"]["w"] == bad, ses["item"]["step"]))
            ses = self.step(ses)["session"]
        self.assertEqual(seen, [(True, "follow"), (True, "spell"), (False, "follow"), (False, "spell")])
        self.group(ses=ses)
        self.assertIsNone(study.start())                # 不会再多出一轮

    def test_more_brings_leftover_reviews(self):
        settings.save({"new_per_day": 4, "review_cap": 0, "backlog_limit": None})
        self.everything()
        self.days(60)
        self.asked()
        settings.save({"new_per_day": 2, "review_cap": 1})
        self.everything()
        o = study.overview()
        self.assertTrue(server.get("/api/home", {})["met"])
        self.assertGreater(o["due"], 1)
        self.assertIsNone(study.start())                # 今天的已经做完
        ses = study.start("smart", True)
        self.assertEqual(ses["review"], 1)
        self.group(ses=ses)
        ses = study.start("review")                     # 只复习也能再加一份
        self.assertEqual((ses["new"], ses["review"]), (0, 1))
        self.assertTrue(server.get("/api/home", {})["met"])
        self.group(ses=ses)
        self.assertEqual(study.overview()["reviewed"], 3)
        self.assertIsNone(study.start())

    def test_more_only_when_there_is_something(self):
        settings.save({"mix": "whole"})
        study.mark_known([w for w in library.index.order if library.index.words[w]["kind"] == "whole"])
        t = stats.report()
        self.assertEqual((t["more"], t["all"], study.start("smart", True)), (False, False, None))

    def test_report_letters_match_first_try(self):
        w = library.index.order[0]
        for misses in ([], [[0, "z"], [1, "z"]]):
            ses = study._open("practice", "free", [[w]], [])
            study.answer_typed(ses["id"], ses["turn"], w, 0, misses)
        row = stats.report()["stages"][0]
        self.assertEqual((row["n"], row["ok"], row["letters"]), (1, 1, 0))

    def test_forgotten_meaning_is_asked_again(self):
        settings.save({"new_per_day": 3})
        ses = self.until("check")
        w, ids = ses["item"]["w"], ses["senses"]
        self.assertEqual(ids, [x["id"] for x in library.core_senses(w)])
        c = self.cards(w)
        self.assertEqual({(c[i]["last"], c[i]["due"] - settings.today()) for i in ids}, {(None, 1)})     # 意思辨义时才评分
        self.assertEqual(c[w + "#spell"]["ivl"], 2)
        study.peek(ses["id"], ses["turn"], ids[0])                  # 看过提示也算不记得
        ses = study.answer_check(ses["id"], ses["turn"], dict.fromkeys(ids, True))["session"]
        c = self.cards(w)
        self.assertEqual((c[ids[0]]["ivl"], {v["ivl"] for k, v in c.items() if k != ids[0]}), (1, {2}))
        self.assertEqual(self.bar(ses, "check"), (0, 0, 1, 3, True))
        while not ses["item"]["redo"]:
            ses = self.step(ses)["session"]
        self.assertEqual((ses["item"]["step"], self.bar(ses, "check")), ("follow", (67, 0, 0, 1, True)))     # 先重练，再考意思
        ses = self.step(self.step(ses)["session"])["session"]
        self.assertEqual((ses["item"]["step"], ses["item"]["w"], ses["senses"], ses["peeked"]), ("check", w, ids[:1], []))
        self.assertEqual(self.bar(ses, "check"), (67, 0, 0, 1, True))
        ses = study.answer_check(ses["id"], ses["turn"], {ids[0]: False})["session"]
        self.assertEqual((ses["item"]["w"], ses["item"]["step"], ses["item"]["redo"]), (w, "check", True))        # 还不记得，再考
        ses = study.answer_check(ses["id"], ses["turn"], {ids[0]: True})["session"]
        self.assertIsNone(ses["item"])
        self.assertEqual(self.cards(w), c)                          # 重考不改排期
        t = stats.report()
        row = next(x for x in t["stages"] if (x["part"], x["step"]) == ("new", "check"))
        self.assertEqual((row["n"], row["ok"]), (3, 2))
        self.assertEqual([(x["word"], x["steps"]) for x in t["words"]], [(w, ["check"])])

    def test_meanings_left_for_tomorrow(self):
        """默写完没做辨义：明天接着辨义，按第一次评分；这一轮没了，就当复习考。"""
        settings.save({"new_per_day": 3})
        ses = self.until("check")
        w, ids = ses["item"]["w"], ses["senses"]
        stats.situation(), stats.report(), study.overview()
        self.days(1)
        self.assertEqual(study.start()["item"]["w"], w)
        db.run("DELETE FROM sessions")
        self.assertEqual(study.start("review")["review"], 3)
        self.group({("check", ids[0])}, study.start("review"))
        c = self.cards(w)
        self.assertEqual((c[ids[0]]["ivl"], c[ids[0]]["last"], c[ids[0]]["reps"]), (1, settings.today(), 1))

    def test_known_word_leaves_the_retest(self):
        settings.save({"new_per_day": 2})
        ses = self.until("check")
        w = ses["item"]["w"]
        ses = study.answer_check(ses["id"], ses["turn"], dict.fromkeys(ses["senses"], False))["session"]
        study.mark_known(w)
        path, _ = self.group(ses=study.view(study._load("main")))
        self.assertFalse([p for p in path if p[1] == w or p[2]])

    def old(self, ses, phases, queue, **kw):
        """改成旧版留下的样子。"""
        s = study._load(ses["slot"])
        for k in ("phase", "closed", "batch", "keep", "errs", "round", "lean"):
            del s[k]
        s.update({"phases": phases, "queue": queue, "unknown": [], "unsure": [], "wrong": [], "tally": None, "stages": [], "main": 0, **kw})
        study._save(s)
        return study.start()

    def test_old_round_gets_the_new_order(self):
        """旧版没做完的一轮接着做：辨义挪到默写后面。"""
        settings.save({"new_per_day": 9})
        study.start()
        s, late = study._load("main"), ["new:dictate", "new:recall", "review:check", "review:dictate", "review:recall"]
        steps = lambda words, *k: [{"w": w, "step": x, "redo": False, "of": len(words), "g": 1, "gs": 2} for x in k for w in words]
        a, b = s["groups"]
        ses = self.old(s, late, steps(a, "spell", "check")[2:] + steps(b, "follow", "spell", "check"))
        self.assertEqual(self.bar(ses, "learn"), (22, 2, 0, 9, True))
        path, _ = self.group(ses=ses)
        self.assertEqual([p[0] for p in path], ["spell"] * 5 + ["follow"] * 2 + ["spell"] * 2 + ["dictate"] * 9 + ["recall"] * 9 + ["check"] * 9)

    def test_old_round_with_only_redo_left(self):
        """旧版默写完、正在重练：意思已经排过，不再考一遍；存下来的题序不变。"""
        settings.save({"new_per_day": 9})
        study.start()
        s = study._load("main")
        w = s["new"]
        ses = self.old(s, ["review:check", "review:dictate", "review:recall"], [], part="new", redo=w[:4])
        self.assertEqual(ses["item"], study.start()["item"])
        self.assertEqual(self.bar(ses, "check"), (56, 0, 0, 4, True))
        path, _ = self.group(ses=ses)
        self.assertEqual([p[0] for p in path], ["follow"] * 4 + ["spell"] * 4)

    def test_collocations_take_turns(self):
        settings.save({"new_per_day": 28})
        ses, seen = study.start(), []
        for _ in range(3):
            while ses and ses["item"]:
                if ses["item"]["w"] == "contract" and "drill" in ses:
                    seen.append((ses["item"]["step"], ses["drill"]["contract#n1"]))
                ses = self.step(ses)["session"]
            self.days(60)
            ses = study.start()
        self.assertEqual(seen[:5], [("follow", 0), ("spell", 0), ("dictate", 0), ("recall", 1), ("check", 0)])       # 新词：默写、辨义换着用
        self.assertEqual([n for s, n in seen if s == "check"], [0, 1, 0])

    def test_later_keeps_step_order(self):
        ses = study.start()
        first, n = ses["item"]["w"], len(study._load("main")["groups"][0])
        study.later(ses["id"], ses["turn"])
        q = study._load("main")["queue"]
        self.assertEqual([i["step"] for i in q[:n + 1]], ["follow"] * n + ["spell"])
        self.assertEqual(q[n - 1]["w"], first)
        self.assertEqual(db.value("SELECT COUNT(*) FROM log"), 0)

    def test_restart_continues(self):
        ses = study.start()
        for _ in range(4):
            ses = self.step(ses)["session"]
        db.close()
        library.load()
        again = study.start()
        self.assertEqual((again["id"], again["turn"], again["item"]), (ses["id"], ses["turn"], ses["item"]))

    def test_old_unfinished_group_comes_first(self):
        settings.save({"new_per_day": 10})
        old = ["inspect", "tilt"]
        db.run("INSERT INTO sessions VALUES('main',?)", (json.dumps({"id": "x", "slot": "main", "mode": "new", "words": old, "turn": 0,
               "queue": [{"w": w, "step": s, "retry": False} for s in ("follow", "recall") for w in old]}),))
        self.assertIsNone(study.view(study.active()))
        self.assertFalse(study.overview()["session"])
        ses = study.start()
        self.assertEqual(study._load("main")["groups"][0][:2], old)
        self.assertEqual((ses["new"], len(set(self.words(ses)))), (10, 10))

    def test_two_windows(self):
        ses = study.start()
        self.step(ses)
        with self.assertRaises(study.Stale):
            self.step(ses)
        self.assertEqual(db.value("SELECT COUNT(*) FROM log"), 1)

    def test_dictation_without_sound_is_skipped(self):
        settings.save({"new_per_day": 5})
        w = self.words(study.start())[1]
        self.sounds[w] = b"not audio"
        path, end = self.group()
        self.assertNotIn(("dictate", w, False), path)
        self.assertEqual(end["skipped"], [w])

    def test_dictation_off(self):
        settings.save({"dictation": False})
        path, _ = self.group()
        self.assertNotIn("dictate", [p[0] for p in path])

    def test_daily_limit_and_everything_once(self):
        settings.save({"new_per_day": 10})
        self.everything()
        self.assertEqual(len(study.started_new(settings.today())), 10)
        settings.save({"new_per_day": 50})
        words = [w for new, _ in self.everything() for w in new]
        self.assertEqual((len(words), len(set(words))), (18, 18))
        self.assertEqual(study.overview()["unlearned"], 0)

    def test_one_more_round(self):
        settings.save({"new_per_day": 5})
        self.everything()
        self.assertIsNone(study.start())
        ses = study.start(more=True)
        self.assertEqual(ses["new"], 5)
        self.group(ses=ses)
        self.assertEqual(len(study.started_new(settings.today())), 10)
        settings.save({"new_per_day": 50})
        self.everything()
        self.assertIsNone(study.start(more=True))

    def test_base_word_comes_first(self):
        settings.save({"new_per_day": 5})
        order = []
        for _ in range(6):
            order += [w for new, _ in self.everything() for w in new]
            self.days(1)
        self.assertLess(order.index("bulk"), order.index("bulky"))

    def test_only_one_kind(self):
        settings.save({"mix": "whole"})
        self.assertEqual({w for new, _ in self.everything() for w in new}, {"bulk", "tilt"})


class Review(Base):
    def test_known_and_unknown(self):
        self.everything()
        self.days(2)
        ses = study.start()
        self.assertEqual((ses["part"], ses["new"], ses["item"]["step"]), ("review", 0, "check"))
        w, sense = ses["item"]["w"], ses["senses"][0]
        path, _ = self.group({("check", sense)}, ses)
        self.assertEqual([(s, r) for s, x, r in path if x == w],
                         [("check", False), ("spell", True), ("check", True)])
        self.assertEqual([p[0] for p in path], ["check"] * 28 + ["spell", "check"])      # 忘了的先拼写，再辨义；拼写不会到期
        c = self.cards(w)
        self.assertEqual(c[sense]["lapses"], 1)
        self.assertEqual(c[sense]["due"], settings.today() + c[sense]["ivl"])
        self.assertTrue(all(v["ivl"] > 2 for k, v in c.items() if k != sense and v["last"] == settings.today()))
        self.assertNotEqual(c[w + "#spell"]["last"], settings.today())

    def test_goal_counts_each_word_once(self):
        self.everything()
        self.days(2)
        goal = study.overview()["review_goal"]
        self.assertEqual(goal, 28)
        ses = study.start()
        for _ in range(5):                      # 做到一半，目标不变
            ses = self.step(ses)["session"]
        o = study.overview()
        self.assertGreater(o["reviewed"], 0)
        self.assertEqual(o["review_goal"], goal)

    def test_rounds_go_on_until_nothing_is_wrong(self):
        """第 1 轮辨义，之后每轮先拼写、再辨义，只做还有意思不记得的词。拼写写错不多一轮，也不动排期。"""
        self.everything()
        self.days(2)
        ses = study.start("review")
        a, b, c = self.words(ses, "review")[:3]
        ids = {w: [s["id"] for s in library.core_senses(w)] for w in (a, b, c)}
        spell = {w: self.cards(w)[w + "#spell"] for w in (a, b, c)}
        n, seen, dones = ses["review"], [], []
        wrong = {(1, "check", a), (1, "check", b), (2, "spell", a), (2, "spell", b), (2, "check", b), (3, "check", b)}
        while ses["item"]:
            it, lap = ses["item"], ses["round"]
            w, bad = it["w"], (lap, it["step"], it["w"]) in wrong
            if lap == 2:
                self.assertNotEqual(w, seen[-1][2])         # 刚做过的词不马上再来
            seen.append((lap, it["step"], w))
            dones.append(ses["track"][-1]["done"])
            if it["step"] == "check":
                if lap > 1:
                    self.assertEqual(ses["senses"], ids[w][:1])             # 只考忘了的那个意思
                ses = study.answer_check(ses["id"], ses["turn"], {i: not (bad and i == ids[w][0]) for i in ses["senses"]})["session"]
            else:
                r = study.answer_typed(ses["id"], ses["turn"], "zz" if bad else w)
                self.assertEqual(r["result"]["ok"], not bad)
                ses = r["session"]
            self.assertLess(len(seen), 100)
        laps = [(r, s, sorted(x[2] for x in seen if x[:2] == (r, s))) for r, s in dict.fromkeys(x[:2] for x in seen)]
        self.assertEqual(laps[1:], [(2, "spell", sorted([a, b])), (2, "check", sorted([a, b])),
                                    (3, "spell", [b]), (3, "check", [b]), (4, "spell", [b]), (4, "check", [b])])
        self.assertEqual((laps[0][:2], len(laps[0][2])), ((1, "check"), n))
        self.assertEqual(dones, sorted(dones))
        self.assertEqual({w: self.cards(w)[w + "#spell"] for w in (a, b, c)}, spell)
        self.assertEqual([self.cards(w)[ids[w][0]]["lapses"] for w in (a, b, c)], [1, 1, 0])        # 只按第 1 轮算
        self.assertEqual(db.value("SELECT COUNT(*) FROM log WHERE step='spell' AND first=1 AND day=?", (settings.today(),)), 0)
        self.assertEqual(study.overview()["review_left"], 0)
        rows = {(x["part"], x["step"]): x["n"] for x in stats.report()["stages"]}
        self.assertEqual(rows, {("review", "check"): n, ("redo", "spell"): 2, ("redo", "check"): 2})

    def test_spelling_in_review_can_be_fixed(self):
        """复习的拼写写错，照样能按手误更正，接下来还是考那几个意思。"""
        self.everything()
        self.days(2)
        self.asked()
        settings.save({"review_cap": 1})
        ses = study.start("review")
        w = ses["item"]["w"]
        ses = study.answer_check(ses["id"], ses["turn"], dict.fromkeys(ses["senses"], False))["session"]
        self.assertEqual((ses["round"], ses["item"]["step"], ses["item"]["redo"]), (2, "spell", True))
        r = study.answer_typed(ses["id"], ses["turn"], "zz")
        ses = study.slip(ses["id"], r["session"]["turn"])["session"]
        self.assertEqual((ses["round"], ses["item"]["step"]), (2, "check"))
        ses = study.answer_check(ses["id"], ses["turn"], dict.fromkeys(ses["senses"], True))["session"]
        self.assertIsNone(ses["item"])
        self.assertNotEqual(self.cards(w)[w + "#spell"]["last"], settings.today())

    def test_spelling_never_comes_due(self):
        """只有拼写到期的词不进复习，不算待复习，也不算积压。"""
        self.everything()
        db.run("UPDATE cards SET due=due+50 WHERE kind='sense'")
        self.days(9)
        self.asked()
        settings.save({"new_per_day": 0, "review_cap": 3, "backlog_limit": 0})
        o = study.overview()
        self.assertEqual((o["due"], o["review_left"], o["backlog"], study.relearn_words()), (0, 0, 0, []))
        self.assertIsNone(study.start("review"))
        self.assertTrue(all(r["due"] > 0 for r in stats.situation()["words"]))

    def test_old_review_goes_on_in_rounds(self):
        """旧版做到一半的复习：考过的不再考，默写不做了，不记得的意思先拼写再考。"""
        self.everything()
        self.days(2)
        self.asked()
        settings.save({"review_cap": 3})
        study.start("review")
        first = study._load("review")
        a, b, c = first["review"]
        ia = library.core_senses(a)[0]["id"]
        q = lambda step, *ws, redo=False: [{"w": w, "step": step, "redo": redo} for w in ws]
        old = ["review:dictate", "review:recall"]
        cases = [       # 前三种是分轮以前的，后面是分轮以后、还要默写的
            (dict(phase="review:check", phases=old, queue=q("check", c), redo=[a], forgot={a: [ia]}), 0, [(1, "check", c), (2, "spell", a), (2, "check", a)]),
            (dict(phase="review:check", phases=old, queue=q("follow", a, redo=True) + q("spell", a, redo=True), forgot={a: [ia]}), 0, [(2, "spell", a), (2, "check", a)]),
            (dict(phase="review:dictate", phases=["review:recall"], queue=q("dictate", b, c)), 0, []),
            (dict(phase="review:check", phases=[], queue=q("check", c), forgot={a: [ia]}, round=1, slip=[]), 1, [(1, "check", c), (2, "spell", a), (2, "check", a)]),
            (dict(phase="review:recall", phases=[], queue=q("recall", a, b), forgot={a: [ia]}, round=2, slip=[c]), 1, [(2, "spell", a), (2, "check", a)]),
            (dict(phase="review:recall", phases=[], queue=q("recall", b), forgot={a: [ia]}, round=2, slip=[]), 1, [(2, "check", a)]),
            (dict(phase="review:check", phases=[], queue=q("check", a, redo=True), forgot={a: [ia]}, round=3, slip=[b]), 1, [(3, "check", a)]),
            (dict(phase="review:recall", phases=[], queue=q("recall", b, c, redo=True), closed=[a], round=3, slip=[]), 1, [])]
        for change, laps, want in cases:
            old = json.loads(json.dumps(dict(first, keep=[a, b, c], **change)))
            del old["lean"]
            if not laps:
                del old["round"]
            study._save(old)
            ses, seen = study.view(study._load("review")), []
            self.assertEqual(ses["item"], study.view(study._load("review"))["item"])
            self.assertEqual(ses["id"], first["id"])
            while ses["item"] and len(seen) < 30:
                seen.append((ses["round"], ses["item"]["step"], ses["item"]["w"]))
                ses = self.step(ses)["session"]
            self.assertEqual(seen, want, change)

    def test_old_round_drops_spelling_only_words(self):
        """旧版的一轮里只有拼写到期的词，复习时不再出现；新词还没学完的一轮也一样。"""
        self.everything()
        self.days(2)
        self.asked()
        study.start("review")
        old = study._load("review")
        w = old["review"][0]
        db.run("UPDATE cards SET due=due+50 WHERE word=? AND kind='sense'", (w,))
        old["queue"] = [i for i in old["queue"] if i["w"] != w]
        old.update(keep=list(old["review"]), slip=[])
        del old["lean"]
        study._save(old)
        ses = study.view(study._load("review"))
        self.assertNotIn(w, self.words(ses))
        path, _ = self.group(ses=ses)
        self.assertEqual({p[0] for p in path}, {"check"})

    def test_peeking_in_check_means_unknown(self):
        self.everything()
        self.days(2)
        ses = study.start()
        w, sense = ses["item"]["w"], ses["senses"][0]
        study.peek(ses["id"], ses["turn"], sense)
        self.assertEqual(study.start()["peeked"], [sense])
        self.step(ses)
        self.assertEqual(self.cards(w)[sense]["lapses"], 1)
        self.assertIn(w, study._load("main")["forgot"])

    def test_unknown_word_is_spelled_too(self):
        self.everything()
        w = "contract"
        self.days(2)
        path, _ = self.group({("check", w + "#n1")})
        self.assertEqual(path[-2:], [("spell", w, True), ("check", w, True)])

    def test_new_words_then_review(self):
        settings.save({"new_per_day": 4})
        self.everything()
        self.days(3)
        ses = study.start()
        self.assertEqual((ses["new"], ses["review"]), (4, 4))
        path, _ = self.group(ses=ses)
        self.assertEqual([p[0] for p in path[:12]], ["follow"] * 4 + ["spell"] * 4 + ["dictate"] * 4)
        self.assertEqual([p[0] for p in path[12:]], ["recall"] * 4 + ["check"] * 8)

    def test_review_bar(self):
        """复习各轮合成一条：意思都记得才算过关；拼写写对不算，写错也不退回去。"""
        self.everything()
        self.days(2)
        settings.save({"new_per_day": 0, "review_cap": 0})
        ses = study.start()
        self.assertEqual(ses["review"], 28)
        bad = self.words(ses, "review")[:2]
        wrong, bars, at = {("check", s["id"]) for w in bad for s in library.core_senses(w)}, {}, []
        while ses["item"]:
            it = ses["item"]
            bars.setdefault((it["step"], it["redo"]), self.bar(ses, "review")[:4])
            at.append(ses["track"][-1]["done"])
            ses = self.step(ses, wrong)["session"]
        done = round(26 / 28 * 100)
        self.assertEqual(bars, {("check", False): (0, 0, 0, 28), ("spell", True): (done, 0, 0, 2), ("check", True): (done, 0, 0, 2)})
        self.assertEqual(at, sorted(at))

    def test_review_is_three_times_the_new_words(self):
        self.everything()
        db.run("UPDATE cards SET due=due-9 WHERE word='tilt'")
        self.days(3)
        self.asked()
        settings.save({"new_per_day": 3})
        self.assertIn("tilt", self.words(study.start(), "review"))              # 到期最久的先复习
        self.assertEqual([len(r) for _, r in self.everything()], [9, 9, 9, 1])

    def test_review_only(self):
        settings.save({"new_per_day": 5})
        self.everything()
        self.days(3)
        ses = study.start("review")
        self.assertEqual((ses["mode"], ses["new"], ses["review"]), ("review", 0, 5))
        self.assertEqual(study.view(study.active())["id"], ses["id"])
        self.group(ses=ses)
        self.assertEqual(study.overview()["review_left"], 0)
        self.assertIsNone(study.start("review"))
        self.assertEqual(study.start()["review"], 0)

    def test_first_answer_of_the_day_counts(self):
        self.group()
        w = db.value("SELECT word FROM cards")
        before = self.cards(w)
        study.grade(w + "#spell", w, fsrs.AGAIN, settings.today())
        self.assertEqual(self.cards(w), before)

    def test_cap_counts_words(self):
        self.everything()
        self.days(3)
        self.asked()
        settings.save({"review_cap": 9, "backlog_limit": None})
        o = study.overview()
        self.assertEqual((o["due"], o["review_left"], o["backlog"]), (28, 9, 19))
        groups = self.everything()
        self.assertEqual(sum(len(r) for _, r in groups), 9)
        self.assertEqual(study.overview()["review_left"], 0)
        settings.save({"review_cap": 0})
        self.assertEqual(study.overview()["review_left"], 19)

    def test_backlog_goes_back_to_new(self):
        self.everything()
        db.run("UPDATE cards SET due=due-3 WHERE word IN ('inspect','tilt')")
        self.days(3)
        self.asked()
        settings.save({"review_cap": 5, "backlog_limit": 20, "new_per_day": 2})
        due = study.due_words(settings.today())
        self.assertEqual(study.overview()["relearn_waiting"], 0)      # 当天复习没做完不挪
        self.group(ses=study.start("review"))
        self.assertEqual(study.overview()["review_left"], 0)
        left = study.due_words(settings.today())
        waiting = study.relearn_words()
        self.assertEqual((len(due), len(left), len(waiting)), (28, 20, 3))
        reviewed = study._done(settings.today(), "review")
        for w in {"inspect", "tilt"} - reviewed:
            self.assertIn(w, waiting)
        self.assertEqual(study.overview()["new_left"], 2)
        settings.save({"new_per_day": 50})
        bad = waiting[0]
        ses = study.start()
        self.assertEqual(self.words(ses), waiting)          # 按新词的流程重学
        self.group({("recall", bad)}, ses)
        self.assertEqual(study.relearn_words(), [])
        for w in waiting:
            self.assertEqual(self.cards(w)[w + "#spell"]["last"], settings.today())
        self.assertEqual(self.cards(bad)[bad + "#spell"]["lapses"], 1)
        self.assertEqual(study.overview()["relearned"], 3)

    def test_backlog_off(self):
        self.everything()
        self.days(3)
        settings.save({"review_cap": 5, "backlog_limit": None})
        self.everything()
        self.assertEqual(study.relearn_words(), [])

    def test_practice_does_not_change_schedule(self):
        self.everything()
        self.days(1)
        cards = [tuple(r) for r in db.rows("SELECT * FROM cards ORDER BY id")]
        acc = stats.situation()["words"]
        self.group({("recall", "bulk"), ("check", "tilt#v1")}, study.practice(["bulk", "tilt", "nothing"]))
        self.assertEqual([tuple(r) for r in db.rows("SELECT * FROM cards ORDER BY id")], cards)
        marks = lambda rows: [(r["word"], r.get("ok"), r.get("n"), r.get("d"), r.get("due")) for r in rows]
        self.assertEqual(marks(stats.situation()["words"]), marks(acc))

    def test_quiz_does_not_change_schedule(self):
        with self.assertRaises(ValueError):
            study.drill("quiz")
        settings.save({"new_per_day": 5})
        self.everything()
        rows = lambda: [[tuple(r) for r in db.rows("SELECT * FROM " + x + " ORDER BY 1")] for x in ("cards", "state")]
        before = rows()
        for step in ("dictate", "recall", "check"):
            settings.save({"quiz_step": step})
            ses = study.drill("quiz", 3)
            self.assertEqual([x["name"] for x in ses["track"]], [step])
            w = ses["item"]["w"]
            path, end = self.group({("dictate", w), ("recall", w), ("check", (ses.get("senses") or [0])[0])}, ses)
            self.assertEqual([p[0] for p in path[:3]], [step] * 3)
            self.assertIsNone(end["item"])
        self.assertEqual(rows(), before)
        self.assertEqual(len(study.drill("quiz")["track"]), 1)
        self.assertEqual(len(self.words(study.active())), 5)       # 没有上限就是全部

    def test_old_free_round_can_be_finished(self):
        for mode in ("shuffle", "free"):
            ses = study.view(study._open("practice", mode, [["tilt"]] if mode == "free" else [], [] if mode == "free" else ["tilt"]))
            self.assertIsNone(self.group(ses=ses)[1]["item"])

    def test_only_new_shares_the_round(self):
        settings.save({"new_per_day": 3})
        self.everything()
        self.days(3)
        ses = study.start("smart")
        self.assertEqual((ses["new"], ses["review"]), (3, 3))
        ses = self.step(self.step(ses)["session"])["session"]
        same = study.start("new")
        self.assertEqual((same["id"], same["item"], [x["name"] for x in same["track"]]), (ses["id"], ses["item"], ["learn", "dictate", "recall", "check"]))
        back = study.start("smart")
        self.assertEqual((back["id"], back["item"], len(back["track"])), (ses["id"], ses["item"], 5))
        path, end = self.group(ses=study.start("new"))
        self.assertEqual((path[-1][0], end["item"]), ("check", None))       # 新词的辨义做完就停
        self.assertEqual((study.overview()["new_left"], study.overview()["review_left"]), (0, 3))
        self.assertFalse(stats.goal_met(study.overview()))
        self.assertIsNone(study.start("new"))
        ses = study.start("smart")
        self.assertEqual((ses["part"], ses["review"]), ("review", 3))
        self.group(ses=ses)
        self.assertTrue(stats.goal_met(study.overview()))

    def test_new_words_in_the_middle_of_review(self):
        settings.save({"new_per_day": 3})
        self.everything()
        self.days(3)
        self.group(ses=study.start("new"))
        ses = self.step(study.start("smart"))["session"]
        self.assertIsNone(study.start("new"))                    # 今天的新词学完了，手上的复习还在
        self.assertEqual(study.active()["id"], ses["id"])
        self.assertEqual(study.start("review")["id"], ses["id"])
        settings.save({"new_per_day": 5})
        new = study.start("new")
        self.assertEqual((new["new"], study.active()["id"]), (2, new["id"]))
        self.group(ses=new)
        rest = study.start("review")
        self.assertEqual((rest["id"], rest["item"]["w"], rest["mode"]), (ses["id"], ses["item"]["w"], "review"))

    def test_often_wrong_comes_and_goes(self):
        settings.save({"new_per_day": 3})
        a, b, c = self.words(study.start())
        self.group({("dictate", a), ("dictate", b), ("recall", b)})
        names = lambda k: [x["word"] for x in study.weak(k)]
        self.assertEqual((sorted(names("dictate")), names("recall"), names("check")), (sorted([a, b]), [b], []))
        self.assertEqual(study.weak("recall")[0]["bad"], 1)
        self.group({("dictate", a)}, study.drill("dictate"))      # 又错一次，排到最前
        self.assertEqual([(x["word"], x["bad"], x["n"]) for x in study.weak("dictate")], [(a, 2, 2), (b, 1, 2)])
        self.assertEqual(names("dictate"), [a, b])
        self.group(ses=study.drill("dictate"))                    # 同一天对几次都只算一天
        self.assertEqual(names("dictate"), [a, b])
        self.days(1)
        self.group(ses=study.drill("dictate", 1))                 # a 昨天、今天都对了
        self.assertEqual(names("dictate"), [b])
        self.group(ses=study.practice([a, b]))                    # 随时练的不算
        self.assertEqual(names("dictate"), [b])
        self.group(ses=study.drill("dictate"))
        self.assertEqual(names("dictate"), [])
        with self.assertRaises(ValueError):
            study.drill("dictate")
        study.mark_known(b)
        self.assertEqual(names("recall"), [])                     # 已掌握的不用练

    def test_weak_practice_moves_the_schedule(self):
        settings.save({"new_per_day": 3})
        w = self.words(study.start())[0]
        self.group({("recall", w)})
        self.days(1)
        before = self.cards(w)
        ses = study.drill("recall")
        self.assertEqual([x["name"] for x in ses["track"]], ["recall"])
        path, end = self.group({("recall", w)}, ses)
        self.assertEqual([p[0] for p in path], ["recall", "follow", "spell"])
        now = self.cards(w)
        self.assertEqual((now[w + "#spell"]["last"], now[w + "#spell"]["lapses"]), (settings.today(), before[w + "#spell"]["lapses"] + 1))
        self.assertEqual({k: v for k, v in now.items() if "spell" not in k}, {k: v for k, v in before.items() if "spell" not in k})
        self.group(ses=study.drill("recall"))                     # 同一天只算第一次
        self.assertEqual(self.cards(w), now)

    def test_weak_words_count_as_review_only_when_due(self):
        settings.save({"new_per_day": 3, "review_cap": 2})
        w = self.words(study.start())[0]
        self.group({("recall", w)})
        i = library.core_senses(w)[0]["id"]
        self.days(1)
        self.group({("check", i)}, study.start("review"))
        db.run("UPDATE cards SET due=due+9")
        self.days(2)
        self.asked()
        self.group(ses=study.drill("check"))
        self.assertEqual(study.overview()["reviewed"], 0)         # 没到期
        self.days(1)
        db.run("UPDATE cards SET due=? WHERE id=?", (settings.today(), i))
        self.group({("check", i)}, study.drill("check"))
        self.assertEqual((study.overview()["reviewed"], study.overview()["review_goal"]), (1, 1))
        self.assertNotIn(w, study.due_words(settings.today()))
        self.days(1)
        db.run("UPDATE cards SET due=? WHERE word=?", (settings.today(), w))
        self.assertGreater(len(study.due_today(settings.today())[w]), 1)
        self.group(ses=study.drill("recall"))
        self.assertEqual(study.overview()["reviewed"], 0)         # 意思也到期了，还没考，不算复习过

    def test_weak_check_asks_only_forgotten_meanings(self):
        self.everything()
        w = next(w for w in study.learned_words() if len(library.core_senses(w)) > 1)
        i = library.core_senses(w)[1]["id"]
        db.run("UPDATE cards SET due=? WHERE word=?", (settings.today(), w))
        ses = study.start("review")
        while ses["item"]["step"] != "check" or ses["item"]["w"] != w:
            ses = self.step(ses)["session"]
        self.group({("check", i)}, ses)
        self.assertEqual([(x["word"], x["ids"]) for x in study.weak("check")], [(w, [i])])
        ses = study.drill("check")
        self.assertEqual((ses["item"]["step"], ses["senses"], [x["name"] for x in ses["track"]]), ("check", [i], ["check"]))
        path, end = self.group({("check", i)}, ses)
        self.assertEqual([p[0] for p in path], ["check", "follow", "spell", "check"])
        self.assertEqual(study.weak("check")[0]["bad"], 2)

    def test_weak_round_is_kept_until_another_starts(self):
        settings.save({"new_per_day": 3})
        a, b, c = self.words(study.start())
        self.group({("dictate", x) for x in (a, b, c)})
        ses = self.step(study.drill("dictate", 2))["session"]
        self.assertEqual(study.drill("dictate", 3)["id"], ses["id"])
        self.assertEqual(study.choices()["open"], {"dictate": {"left": 1, "of": 2, "step": "dictate"}})
        self.assertEqual(study.drill("dictate", 3, fresh=True)["review"], 3)
        settings.save({"dictation": False})                       # 平时不听写，专门练还是要听写
        self.assertEqual(study.drill("dictate", 3, fresh=True)["item"]["step"], "dictate")

    def test_choices(self):
        settings.save({"new_per_day": 3})
        x = study.choices()
        self.assertEqual(([(b["name"], b["done"], b["of"]) for b in x["bars"]], x["main"]), ([("learn", 0, 3), ("dictate", 0, 3), ("recall", 0, 3), ("check", 0, 3), ("review", 0, 0)], False))
        self.assertIsNone(study.active())                         # 只是看看，没有开始
        w = study.start("new")["item"]["w"]
        self.assertEqual([b["name"] for b in study.choices()["bars"]], ["learn", "dictate", "recall", "check", "review"])
        self.group({("dictate", w)}, study.start("new"))
        x = study.choices()
        self.assertEqual([(b["done"], b["ok"], b["bad"], b["of"]) for b in x["bars"][:4]], [(1, 3, 0, 3), (1, 3, 1, 3), (1, 3, 0, 3), (1, 3, 0, 3)])
        self.assertEqual(x["size"], {"dictate": 1, "recall": 0, "check": 0, "today": 3, "quiz": 3})
        self.assertEqual((x["weak"]["dictate"][0]["word"], x["weak"]["dictate"][0]["bad"]), (w, 1))
        self.assertEqual({c["word"] for c in study.flash()}, set(study.learned_words()))
        settings.save({"n_today": 2})
        self.assertEqual(len(study.flash()), 2)

    def test_undo_known(self):
        settings.save({"new_per_day": 3})
        ses = self.step(study.start())["session"]
        w = ses["item"]["w"]
        study.mark_known([w])
        self.assertNotIn(w, self.words(study.view(study.active())))
        study.undo_known([w])
        back = study.view(study.active())
        self.assertEqual((back["item"], back["new"], study.state_of(w)["status"]), (ses["item"], 3, "new"))
        with self.assertRaises(study.Stale):
            study.undo_known([w])
        study.mark_known([w])                                     # 接着作答以后再撤销：单词加回来，手上的不动
        now = self.step(study.view(study.active()))["session"]
        study.undo_known([w])
        self.assertEqual((study.view(study.active())["item"], study.state_of(w)["status"]), (now["item"], "new"))

    def test_practice_takes_turns(self):
        words = library.index.order[:10]
        first = self.words(study.practice(words))
        self.assertEqual(first, words[:7])
        self.assertEqual(self.words(study.practice(words)), first)     # 没练就离开，还是这几个
        self.group(ses=study.practice(words))
        self.assertEqual(self.words(study.practice(words))[:3], words[7:])

    def test_practice_keeps_the_open_group(self):
        ses = self.step(study.start())["session"]
        p = study.practice(["bulk"])
        self.assertEqual(study.view(study.active())["id"], p["id"])
        self.group(ses=p)
        study.leave_practice()
        self.assertEqual(study.view(study.active())["item"], ses["item"])

    def test_mastered(self):
        self.everything()
        db.run("UPDATE cards SET ivl=21 WHERE word='bulk'")
        db.run("UPDATE cards SET ivl=21 WHERE word='tilt' AND kind='sense'")
        db.run("UPDATE cards SET ivl=21 WHERE word='contract' AND id != 'contract#n1'")
        self.assertEqual([study.levels()[w] for w in ("bulk", "tilt", "contract")], ["known", "known", "learning"])        # 只看意思，不看拼写

    def test_mark_known_leaves_the_group(self):
        ses = study.start()
        w = ses["item"]["w"]
        study.mark_known(w)
        self.assertNotIn(w, [i["w"] for i in study._load("main")["queue"]] + self.words(ses))
        self.assertEqual(study.levels()[w], "known")
        study.unmark_known(w)
        self.assertEqual(study.levels()[w], "new")


class Yesterday(Base):
    """复习第 1 轮：上次学的单词全部考一遍，中间断了几天也一样，加上到期的意思。"""

    def learn(self, n=7, wrong=()):
        settings.save({"new_per_day": n})
        ses = study.start("new")
        words = self.words(ses, "new")
        self.group(wrong, ses)
        return words

    def test_all_meanings_of_yesterdays_words(self):
        words = self.learn()
        self.assertEqual(study.start("review"), None)       # 当天学的当天不考
        self.days(1)
        self.assertEqual(study.due_words(settings.today()), {})     # 按排期还没到
        o = study.overview()
        self.assertEqual((o["review_left"], o["review_goal"], o["recent"], o["backlog"]), (7, 7, 7, 0))
        self.assertFalse(stats.goal_met(o))
        before, ses, asked = {w: self.cards(w) for w in words}, study.start("review"), {}
        while ses["item"]:
            self.assertEqual(ses["item"]["step"], "check")          # 都记得就不用写
            asked[ses["item"]["w"]] = set(ses["senses"])
            ses = self.step(ses)["session"]
        self.assertEqual(asked, {w: {x["id"] for x in library.core_senses(w)} for w in words})
        for w in words:
            for k, c in self.cards(w).items():
                if k.endswith("#spell"):
                    self.assertEqual(c, before[w][k])
                else:
                    self.assertEqual(c["last"], settings.today())
                    self.assertGreater(c["due"], before[w][k]["due"])
        o = study.overview()
        self.assertEqual((o["review_left"], o["reviewed"], o["review_goal"], o["recent"]), (0, 7, 7, 0))
        self.assertIsNone(study.start("review"))
        self.days(1)                                        # 再过一天只按排期
        self.assertEqual(study.due_today(settings.today()), study.due_words(settings.today()))

    def test_forgotten_goes_to_second_round(self):
        words = self.learn()
        self.days(1)
        i = library.core_senses(words[0])[0]["id"]
        path, _ = self.group({("check", i)}, study.start("review"))
        self.assertEqual([p[0] for p in path], ["check"] * 7 + ["spell", "check"])
        self.assertEqual(self.cards(words[0])[i]["lapses"], 1)

    def test_after_a_break(self):
        """中间断开：考的是断开以前最后一次学的，不管隔几天、到没到期。"""
        for gap in (2, 5, 30):
            words = self.learn(4)
            db.run("UPDATE cards SET due=due+90")                    # 都没到期，也要考
            self.days(gap)
            self.assertEqual(study.due_words(settings.today()), {})
            self.assertEqual((study.overview()["recent"], study.overview()["review_left"]), (4, 4))
            self.assertEqual(set(self.words(study.start("review"))), set(words))
            self.group(ses=study.start("review"))
            self.assertEqual(study.overview()["review_left"], 0)
            db.run("UPDATE cards SET due=due+90")
            self.days(1)                                        # 考过了，没学新词的日子不会反复考
            self.assertEqual(study.overview()["review_left"], 0)

    def test_half_done_before_the_break(self):
        words = self.learn(4)
        self.days(1)
        ses = study.start("review")
        first = ses["item"]["w"]
        self.step(ses)
        db.run("UPDATE cards SET due=due+90")
        self.days(3)
        self.assertEqual(set(study.due_today(settings.today())), set(words) - {first})
        out = self.group(ses=study.start("review"))[0]
        self.assertEqual({p[1] for p in out}, set(words) - {first})

    def test_review_skipped_on_a_learning_day(self):
        """那天只学了新词、没复习：再前一次学的也还要考，算在每天的复习量里。"""
        old = self.learn(4)
        self.days(1)
        new = self.learn(4)
        db.run("UPDATE cards SET due=due+90")
        self.days(4)
        o = study.overview()
        self.assertEqual((o["recent"], o["review_left"]), (4, 8))
        settings.save({"review_cap": 3, "backlog_limit": None})
        o = study.overview()
        self.assertEqual((o["review_left"], o["backlog"]), (7, 1))
        got = set(self.words(study.start("review")))
        self.assertTrue(set(new) < got <= set(new) | set(old))

    def test_not_counted_in_the_cap(self):
        old = self.learn(10)
        self.days(1)
        new = self.learn(5)
        self.days(1)
        settings.save({"review_cap": 4, "backlog_limit": 0})
        due = set(study.due_words(settings.today()))
        self.assertTrue(set(old) <= due and not due & set(new))
        o = study.overview()
        self.assertEqual((o["review_left"], o["review_goal"], o["recent"], o["backlog"]), (9, 9, 5, 6))
        got = set(self.words(study.start("review"), "review"))
        self.assertTrue(set(new) < got)
        self.assertEqual(len(got), 9)
        self.group(ses=study.start("review"))
        self.assertEqual(study.overview()["review_left"], 0)
        self.assertEqual(set(study.relearn_words()), set(old) - got)        # 挪回新词的只有积压的

    def test_on_the_phone(self):
        words = self.learn(3)
        self.days(1)
        due = study.phone_due()
        self.assertEqual({w for w, _ in due}, set(words))
        for w, i in due:
            self.assertTrue(study.phone_answer(i, w != words[0])["counted"])
        self.assertEqual(study.phone_due(), [])
        self.assertEqual(set(study.due_today(settings.today())), {words[0]})     # 不记得的还要在电脑上拼写、再考


class Past(Base):
    """回看和改成绩：改成写对、记得以后，和一开始就做对完全一样。"""

    def play(self, wrong, fix):
        """学完一轮。wrong(题) 决定写错没有；fix(这一批里的第几题, 换到下一批了没有) 决定做完后马上改，还是留到这一批最后再改。"""
        ses, fixed = study.start(), 0
        while ses["item"]:
            it = ses["item"]
            if it["step"] == "check":
                r = study.answer_check(ses["id"], ses["turn"], {i: not wrong(it) for i in ses["senses"]}, 1000)
            else:
                r = study.answer_typed(ses["id"], ses["turn"], "zz" if wrong(it) and it["step"] != "follow" else it["w"], 1000)
            ses = r["session"]
            last = len({i["w"] for i in self.raw(ses)["queue"] if i["step"] == it["step"] and i["redo"] == it["redo"]}) == 1
            if fix == "now" or last or self.raw(ses)["shut"]:
                for x in study.past(ses["id"])["list"]:
                    if not x["ok"] and x["can"]:
                        ses = study.revise(ses["id"], ses["turn"], x["at"], {i: True for i in x["results"]} if x["step"] == "check" else None)["session"]
                        fixed += 1
        return ses, fixed

    def raw(self, ses):
        return next(x for x in map(study._load, study.SLOTS) if x and x["id"] == ses["id"])

    def world(self):
        log = [tuple(r) for r in db.rows("SELECT word, mode, step, card, ok, first FROM log ORDER BY word, step, card, id")]
        return [tuple(r) for r in db.rows("SELECT * FROM cards ORDER BY id")], [tuple(r) for r in db.rows("SELECT * FROM state ORDER BY word")], log, db.value("SELECT COUNT(*) FROM letter_log")

    def test_fixed_is_the_same_as_right(self):
        out = []
        for how in ("right", "now", "late"):
            self.tearDown(); self.setUp(); self.clock = START
            settings.save({"new_per_day": 9})
            fixed = 0
            for day in range(5):
                while study.start():
                    fixed += self.play(lambda it: how != "right" and it["w"][-1] in "aetnd", how)[1]
                self.days(1)
            self.assertEqual(fixed > 20, how != "right")
            out.append(self.world())
        self.assertTrue(any(r[4] for r in out[0][2]))
        self.assertEqual(out[0], out[1])
        self.assertEqual(out[0], out[2])

    def test_check_can_be_changed_both_ways(self):
        settings.save({"new_per_day": 7})
        ses = self.until("check")
        a, ids = ses["item"]["w"], ses["senses"]
        ses = study.answer_check(ses["id"], ses["turn"], {i: True for i in ids})["session"]
        x = study.past(ses["id"])["list"][-1]
        self.assertEqual((x["w"], x["results"]), (a, {i: True for i in ids}))
        ses = study.revise(ses["id"], ses["turn"], x["at"], {i: i != ids[0] for i in ids})["session"]
        self.assertEqual(self.cards(a)[ids[0]]["ivl"], 1)
        self.assertIn(a, self.raw(ses)["redo"])
        self.assertEqual(self.raw(ses)["forgot"], {a: [ids[0]]})
        self.assertEqual(db.value("SELECT ok FROM log WHERE card=?", (ids[0],)), 0)
        self.assertEqual(self.bar(ses, "check")[1:4], (0, 1, 7))
        ses = study.revise(ses["id"], ses["turn"], x["at"], {i: True for i in ids})["session"]
        self.assertEqual((self.raw(ses)["redo"], self.raw(ses)["forgot"]), ([], {}))
        self.assertEqual(self.bar(ses, "check")[1:4], (1, 0, 7))
        with self.assertRaises(study.Stale):
            study.revise(ses["id"], ses["turn"] - 1, x["at"], {i: True for i in ids})
        with self.assertRaises(ValueError):
            study.revise(ses["id"], ses["turn"], x["at"], {})

    def test_last_of_a_batch_can_still_be_changed(self):
        settings.save({"new_per_day": 1})
        ses = self.until("recall")
        w = ses["item"]["w"]
        ses = self.step(ses, {("recall", w)})["session"]
        self.assertEqual((ses["item"]["step"], ses["item"]["redo"], ses["past"]), ("follow", True, 1))
        ses = study.revise(ses["id"], ses["turn"], study.past(ses["id"])["list"][0]["at"])["session"]
        self.assertEqual((ses["item"]["step"], ses["item"]["redo"], ses["past"]), ("check", False, 1))
        ids = ses["senses"]
        ses = study.answer_check(ses["id"], ses["turn"], {i: True for i in ids})["session"]         # 整轮的最后一题
        self.assertIsNone(ses["item"])
        ses = study.revise(ses["id"], ses["turn"], study.past(ses["id"])["list"][0]["at"], {i: False for i in ids})["session"]
        self.assertEqual((ses["item"]["step"], ses["item"]["redo"]), ("follow", True))

    def test_looking_back_only_in_this_batch(self):
        settings.save({"new_per_day": 8})
        ses = study.start()
        for n in range(3):
            self.assertEqual(ses["past"], n)
            ses = self.step(ses)["session"]
        ses = self.until("spell", ses)
        self.assertEqual(ses["past"], 0)                    # 拼写时不能翻看刚跟写过的
        ses = self.step(self.step(ses)["session"])["session"]
        self.assertEqual([x["step"] for x in study.past(ses["id"])["list"]], ["spell", "spell"])
        ses = self.until("dictate", ses)
        self.assertEqual(ses["past"], 1)                    # 刚换环节，只剩上一题
        ses = study.answer_typed(ses["id"], ses["turn"], ses["item"]["w"])["session"]
        self.assertEqual([x["step"] for x in study.past(ses["id"])["list"]], ["dictate"])

    def test_known_words_leave_the_list(self):
        settings.save({"new_per_day": 7})
        ses = self.until("recall")
        a = ses["item"]["w"]
        ses = self.step(self.step(ses, {("recall", a)})["session"])["session"]
        study.mark_known(ses["item"]["w"])
        ses = study.view(study._load("main"))
        x = study.past(ses["id"])["list"]
        self.assertEqual((len(x), x[0]["w"]), (2, a))
        study.revise(ses["id"], ses["turn"], x[0]["at"])
        self.assertEqual(self.cards(a)[a + "#spell"]["ivl"], 2)
        study.mark_known(a)
        self.assertEqual(len(study.past(ses["id"])["list"]), 1)

    def test_peeked_or_blank_cannot_be_right(self):
        settings.save({"new_per_day": 7})
        ses = self.until("recall")
        ses = study.answer_typed(ses["id"], ses["turn"], "")["session"]
        self.assertFalse(study.past(ses["id"])["list"][0]["can"])
        ses = self.until("check", ses)
        ids = ses["senses"]
        study.peek(ses["id"], ses["turn"], ids[0])
        ses = study.answer_check(ses["id"], ses["turn"], {i: True for i in ids})["session"]
        x = study.past(ses["id"])["list"][-1]
        self.assertNotIn(ids[0], x["can"])
        with self.assertRaises(study.Stale):
            study.revise(ses["id"], ses["turn"], x["at"], {i: True for i in ids})


class Pick(Base):
    """自选：选哪些单词就学哪些，算进复习安排。"""

    def learn(self, n=7):
        settings.save({"new_per_day": n})
        ses = study.start()
        words = self.words(ses, "new")
        self.group(ses=ses)
        return words

    def test_new_words_use_todays_quota(self):
        settings.save({"new_per_day": 10})
        ses = study.start()
        first = self.words(ses, "new")
        mine = [first[0], [w for w in library.index.order if w not in first][0]]
        ses = study.pick(mine)
        self.assertEqual((ses["mode"], ses["new"], ses["review"]), ("pick", 2, 0))
        main = study._load("main")["new"]
        self.assertEqual(len(main), 8)
        self.assertFalse(set(main) & set(mine))
        self.assertEqual(study.overview()["new_left"], 8)
        path, _ = self.group(ses=study.pick())
        self.assertEqual({p[0] for p in path}, {"follow", "spell", "dictate", "recall", "check"})
        self.assertEqual([study.state_of(w)["status"] for w in mine], ["learning"] * 2)
        self.assertEqual(study.overview()["new_left"], 8)
        out = self.everything()
        self.assertEqual(sum(len(x[0]) for x in out), 8)
        self.assertEqual(study.overview()["new_done"], 10)

    def test_waiting_new_words_are_not_given_elsewhere(self):
        settings.save({"new_per_day": 3})
        mine = library.index.order[:2]
        study.pick(mine)
        self.assertEqual(study.overview()["new_left"], 1)
        got = [w for x in self.everything() for w in x[0]]
        self.assertEqual(len(got), 1)
        self.assertFalse(set(got) & set(mine))
        self.assertFalse(stats.goal_met(study.overview()))
        self.days(1)                                        # 隔天还没学，不占新一天的名额，也不排给别的一轮
        self.assertEqual(study.overview()["new_left"], 3)
        self.assertFalse(set(self.words(study.start(), "new")) & set(mine))

    def test_not_due_words_move_their_dates(self):
        words = self.learn()
        self.days(2)
        self.group(ses=study.start("review"))
        self.days(1)
        w = next(w for w in words if w not in study.due_today(settings.today()))
        before = self.cards(w)
        ses = study.pick([w])
        path, _ = self.group(ses=ses)
        self.assertEqual([p[0] for p in path], ["check"])
        after, spell = self.cards(w), w + "#spell"
        self.assertEqual(after[spell], before[spell])       # 只考意思，拼写不动
        self.assertTrue(all(after[k]["due"] > before[k]["due"] and after[k]["last"] == settings.today() for k in before if k != spell))
        self.assertEqual({r[0] for r in db.rows("SELECT mode FROM log WHERE day=? AND word=?", (settings.today(), w))}, {"pick"})
        self.assertNotIn(w, study.reviewed_words(settings.today()))
        self.group(ses=study.pick([w]))                     # 当天再来一遍，不再往后推
        self.assertEqual(self.cards(w), after)

    def test_not_due_and_wrong_comes_back_sooner(self):
        words = self.learn()
        for _ in range(3):
            self.days(2)
            self.everything()
        first = lambda w: library.core_senses(w)[0]["id"]
        w = max(words, key=lambda w: self.cards(w)[first(w)]["ivl"])
        self.days(1)
        before = self.cards(w)[first(w)]
        self.assertGreater(before["due"], settings.today())
        path, _ = self.group({("check", first(w))}, study.pick([w]))
        self.assertEqual([p[0] for p in path], ["check", "spell", "check"])
        now = self.cards(w)[first(w)]
        self.assertLess(now["ivl"], before["ivl"])
        self.assertEqual(now["lapses"], before["lapses"] + 1)

    def test_due_words_count_as_todays_review(self):
        words = self.learn()
        self.days(2)
        o = study.overview()
        w = words[0]
        self.assertIn(w, study.due_today(settings.today()))
        study.start("review")
        self.group(ses=study.pick([w]))
        self.assertEqual(study.reviewed_words(settings.today()), {w})
        self.assertEqual(study.overview()["review_left"], o["review_left"] - 1)
        self.assertNotIn(w, study._load("review")["review"])

    def test_known_words_start_over(self):
        a, b = library.index.order[0], self.learn()[0]
        b = next(w for w in db.rows("SELECT word FROM state WHERE status='learning'") if w[0] != a)[0]
        study.mark_known([a, b])
        ses = study.pick([a, b])
        self.assertEqual((ses["new"], study.state_of(a)["status"]), (2, "known"))         # 还没学完，先不动
        self.group(ses=ses)
        for w in (a, b):
            st = study.state_of(w)
            self.assertEqual((st["status"], st["relearn"], st["known_by"]), ("learning", None, None))
            self.assertEqual(self.cards(w)[w + "#spell"]["last"], settings.today())

    def test_goes_on_later_or_starts_again(self):
        words = self.learn(9)
        ses = study.pick(words[:4])
        ses = self.step(ses)["session"]
        study.start()                                       # 去做别的，再回来
        self.assertEqual(study.choices()["open"]["pick"], {"of": 4, "left": 3})
        again = study.pick()
        self.assertEqual((again["id"], again["item"]), (ses["id"], ses["item"]))
        self.assertEqual(study.pick(words[:2])["review"], 2)
        self.group(ses=study.pick())
        with self.assertRaises(ValueError):
            study.pick()
        with self.assertRaises(ValueError):
            study.pick(["nosuchword"])

    def test_mixed_and_summary(self):
        words = self.learn()
        other = next(w for w in library.index.order if w not in words)
        ses = study.pick([words[0], other])
        self.assertEqual((ses["new"], ses["review"], ses["track"][-1]["name"]), (1, 1, "review"))
        self.group(ses=ses)
        self.assertIn("pick", [x["part"] for x in stats.report()["stages"]])
        self.assertIn(words[0], study.phone_today())
        study.mark_known(other)
        self.assertEqual([r for r in stats.situation()["words"] if r["word"] == other][0]["off"], 1)


class Days(Base):
    def test_day_starts_at_four(self):
        self.clock = dt.datetime(2030, 1, 11, 3, 59)
        a = settings.today()
        self.clock = dt.datetime(2030, 1, 11, 4, 0)
        self.assertEqual(settings.today(), a + 1)

    def test_only_today(self):
        settings.save({"new_per_day": 5}, only_today=True)
        self.assertEqual(settings.current()["new_per_day"], 5)
        self.days(1)
        self.assertEqual(settings.current()["new_per_day"], 50)
        settings.save({"new_per_day": 7}, only_today=True)
        settings.save({"new_per_day": 30})
        self.assertEqual(settings.current()["new_per_day"], 30)

    def test_bad_settings_are_refused(self):
        for bad in ({"new_per_day": -1}, {"new_per_day": 5000}, {"new_per_day": "5"}, {"retention": 1}, {"accent": "x"},
                    {"dictation": 1}, {"nothing": 1}, {"review_cap": 5, "mix": "x"}):
            with self.assertRaises(settings.BadSetting):
                settings.save(bad)
        self.assertEqual(settings.current(), settings.DEFAULTS)

    def test_estimate(self):
        days = lambda changes, **k: estimate.report(changes, **k)["days"]
        n = len(library.index.words)
        self.assertEqual(days({}), 1)
        self.assertEqual(days({"new_per_day": 10}), 3)
        self.assertIsNone(days({"new_per_day": 0}))
        off = {"review_cap": 0, "backlog_limit": None}
        for mix in ("split", "whole"):          # 只算会学到的那一种
            r = estimate.report({"new_per_day": 2, "mix": mix, **off})
            self.assertEqual(r["left"], sum(w["kind"] == mix for w in library.index.words.values()))
            self.assertEqual((r["left"] + r["other"], r["days"]), (n, -(-r["left"] // 2)))
        settings.save({"new_per_day": 2, **off})
        self.assertEqual(days({"new_per_day": 12}, only_today=True), 1 - (-(n - 12) // 2))   # 只改今天，明天起仍是 2 个
        settings.save({"new_per_day": 12}, only_today=True)
        self.assertEqual(days({}), 1 - (-(n - 12) // 2))
        settings.save({"new_per_day": 50})
        self.assertEqual(settings.current()["new_per_day"], 50)
        settings.save({"new_per_day": 5})
        self.everything()                       # 今天的 5 个学完了，从明天数起
        self.assertEqual(days({}), -(-(n - 5) // 5))
        settings.save({"new_per_day": 50})
        self.everything()
        self.assertEqual(days({}), 0)

    def test_group_across_midnight(self):
        ses = self.until("recall")
        self.days(1)
        self.group(ses=ses)
        self.assertEqual(len(study.started_new(settings.today())), ses["new"])


class FullLibrary(Base):
    def test_every_part_of_speech_can_be_practised(self):
        """有搭配的词性都能练；只有 11 个没有搭配的冷僻意思只显示、不考。"""
        old = {"secular", "resistant", "slick", "hardy", "timely", "daisy", "cardiac", "lethal", "refuge", "whatsoever", "inland"}
        left = set()
        for w, e in library.index.words.items():
            for pos in {s["pos"] for s in e["senses"]}:
                ss = [s for s in e["senses"] if s["pos"] == pos]
                if not any(s["core"] and library.drill(s, 0) is not None for s in ss):
                    left.add((w, pos))
                    self.assertFalse(any(s["core"] for s in ss), (w, pos))
        self.assertEqual({w for w, _ in left}, old)
        self.assertEqual(len(left), 11)

    def test_express_has_all_its_parts_of_speech(self):
        e = library.get("express")
        self.assertEqual([s["pos"] for s in library.core_senses("express")], ["v.", "adj.", "adj.", "n.", "adv."])
        self.assertEqual(len(library.core_senses("conduct")), 4)            # 有搭配的意思都要考，才能标记
        for w, x in library.index.words.items():
            for s in x["senses"]:
                self.assertTrue(s["core"] or not s["coll"], s["id"])
        self.assertEqual(len({s["id"] for s in e["senses"]}), 5)
        for w, pos in (("second", "adj."), ("way", "adv."), ("make", "n."), ("near", "v."), ("either", "adj.")):
            self.assertIn(pos, [s["pos"] for s in library.core_senses(w)], w)

    def test_verb_forms_are_noted(self):
        """词形是动词变化的单词，都写明是哪个动词、哪种形式，搭配里能找到它。"""
        ws = {w: library.also(w) for w, e in library.index.words.items() if e.get("also")}
        self.assertEqual(len(ws), 476)
        for w, a in ws.items():
            verb = library.get(a["w"])
            self.assertTrue(any(s["pos"].startswith(("v", "aux")) for s in verb["senses"]), w)
            self.assertIn(a["form"], ("过去式", "过去分词", "过去式、过去分词", "旧时的过去式、过去分词", "现在分词"), w)
            self.assertEqual(w.endswith("ing"), a["form"] == "现在分词", w)
            at = a["coll"]["at"]
            self.assertTrue(at and a["coll"]["en"][at[0][0]:at[0][1]].lower() == w, w)
        self.assertEqual((ws["provided"]["w"], ws["found"]["w"], ws["left"]["w"], ws["drunk"]["form"]), ("provide", "find", "leave", "过去分词"))
        self.assertFalse([w for w, e in library.index.words.items() for s in e["senses"] if "过去分词" in s["zh"] or "现在分词" in s["zh"]])

    def test_words_that_sound_the_same_are_known(self):
        for accent in ("uk", "us"):
            for w in ("their", "there"):
                self.assertTrue(library.echo(w, accent), w)
            self.assertFalse(library.echo("international", accent))

    def files(self):
        return sorted((ROOT / "words").glob("*.json"))

    def test_turning_order(self):
        line, at = library.index.line, library.index.spot
        i = at["commitment"][0]
        self.assertEqual(line[i - 4:i + 2], ["commit", "committee", "commission", "committed", "commitment", "consider"])
        t = library.turn("commitment")
        self.assertEqual((t["stem"], t["n"], t["of"]), (["com", "mit"], 5, 5))

    def test_full(self):
        """完整词库能载入，并能开始学习、筛词，看单词库和单词情况。"""
        listed = [w["word"] for f in self.files() for w in json.loads(f.read_text("utf-8"))["words"]]
        self.assertEqual(len(listed), len(set(listed)))
        self.assertEqual(set(library.index.words), set(listed))
        self.assertGreaterEqual(len(listed), 11695)
        self.assertTrue(study.start())
        self.assertTrue(study.screen_page())
        self.assertEqual(stats.table()["counts"]["word"], len(listed))
        self.assertEqual(len(stats.situation()["words"]), len(listed))
        self.assertNotIn("", [r["topic"] for r in stats.table()["columns"]["whole"]])

    def test_split_and_whole_are_seven_to_three(self):
        for quota, whole in ((10, 3), (20, 6), (50, 15)):
            today = []
            old, study.started_new = study.started_new, lambda day: set(today)
            try:
                for _ in range(3):
                    today = []
                    while len(today) < quota:
                        group = study._pick_new(settings.current(), settings.today(), quota - len(today))
                        for w in group:
                            db.run("INSERT INTO state(word,status) VALUES(?,'known')", (w,))
                        today = today + group
                    self.assertEqual(sum(library.index.words[w]["kind"] == "whole" for w in today), whole)
            finally:
                study.started_new = old

    def test_tags_count_root_and_base_apart(self):
        tags = lambda w, part: {t["short"]: t["count"] for s in library.slots(w) if s["part"] == part for t in s["tags"]}
        self.assertEqual(tags("landmark", "land"), {"前": 2, "后": 4, "根": 2, "基词": 11})
        self.assertEqual(list(tags("landmark", "mark")), ["前", "后", "基词"])
        for w in ("landmark", "contract", "ecosystem", "remark"):       # 标签上的数和点开的个数一致
            for s in library.slots(w):
                for t in s.get("tags", []):
                    self.assertEqual(len({g["part"] for g in library.combos(w, s["part"], t["kind"])}), t["count"], (w, t))

    def test_combos_tell_which_side(self):
        got = {x["word"]: (g["at"], x["direct"]) for g in library.combos("landmark", "land", "base") for x in g["words"]}
        self.assertEqual((got["landslide"], got["woodland"]), (("after", True), ("before", False)))
        self.assertEqual({g["at"] for g in library.combos("contract", "con-", "root")}, {""})

    def test_near_words_show_all_meanings(self):
        """近反义词列出全部意思，只有一个标成和当前意思相关。"""
        mark = lambda w, pos, zh: [z for _, row in library.glosses({"w": w, "pos": pos, "zh": zh}) for z, hit in row if hit]
        self.assertEqual(mark("lean", "v.", "倾斜"), ["倾斜"])
        self.assertEqual(mark("clog", "v.", "堵塞"), ["堵塞，阻塞"])
        self.assertEqual(mark("tie", "n.", "纽带"), ["纽带"])               # 不是“领带”
        self.assertEqual(library.glosses({"w": "give up", "pos": "v.", "zh": "放弃"}), [["v.", [["放弃", True]]]])     # 词库里没有
        for w in library.index.words.values():
            for s in w["senses"]:
                for x in s["syn"] + s["ant"]:
                    rows = library.glosses(x)
                    self.assertEqual(sum(hit for _, row in rows for _, hit in row), 1, (w["word"], x))
                    full = library.index.words.get(x["w"])
                    if full:
                        text = "".join(z for _, row in rows for z, _ in row)
                        self.assertTrue(all(z in text for m in full["senses"] if m["core"] for z in library._pieces(m["zh"])), x)

    def test_compound_has_no_useless_empty_slot(self):
        kinds = lambda w: [(s["kind"], s["part"]) for s in library.slots(w)]
        self.assertEqual(kinds("landmark"), [("base", "land"), ("base", "mark")])
        self.assertEqual(kinds("network")[-1], ("suffix", None))        # 还能加 -ing
        self.assertEqual(kinds("bulky")[0], ("prefix", None))           # 其他单词照旧

    def test_every_sense_with_parts_has_derive(self):
        for w in library.index.words.values():
            for s in w["senses"]:
                self.assertTrue(not w["parts"] or s["derive"], s["id"])


class Stats(Base):
    def test_numbers_match_the_log(self):
        w = study.start()["item"]["w"]
        self.group({("recall", w), ("dictate", w)})
        self.everything()
        book = lambda: {b["word"]: b["wrong"] for b in stats.table()["lists"]["book"]}
        self.assertEqual(book(), {w: 2})
        self.days(2)
        ses = study.start()
        self.group({("check", ses["senses"][0])}, ses)
        day = settings.today()
        rows = {r["word"]: r for r in stats.situation()["words"]}
        self.assertEqual(len(rows), 28)
        for x, r in rows.items():
            log = db.rows("SELECT ok FROM log WHERE word=? AND first=1 AND step!='follow' AND mode!='practice'", (x,))
            self.assertEqual((r["ok"], r["n"]), (sum(i[0] for i in log), len(log)))
            self.assertEqual(r["ago"], day - db.value("SELECT MAX(day) FROM log WHERE word=?", (x,)))
            cards = db.rows("SELECT * FROM cards WHERE word=?", (x,))
            self.assertEqual(r["due"], min(c["due"] for c in cards if c["kind"] == "sense") - day)
            self.assertEqual(r["lapses"], sum(c["lapses"] for c in cards))
            self.assertEqual([i["lapses"] for i in stats.records(x)["items"]], [next(c["lapses"] for c in cards if c["id"] == i) for i in library.card_ids(x)])
        self.assertEqual({x for x, r in rows.items() if r["due"] <= 0}, set(study.due_words(day)))
        levels = study.levels()
        self.assertEqual({x: r["state"] for x, r in rows.items()}, levels)
        self.assertEqual(stats.brief(), {"ms": 0, "total_ms": 0, "streak": 0, "stages": {}, "learned": sum(v != "new" for v in levels.values()), "words": 28})
        lists = stats.table()["lists"]
        self.assertEqual([(s["word"], s["wrong"]) for s in lists["senses"]], [(ses["item"]["w"], 1)])
        self.assertEqual(book(), {w: 2})        # 只有一天写对，还在

    def test_time_on_the_study_page(self):
        stats.add_time(9000)
        self.assertEqual(stats.add_time(10**9)["ms"], 69000)       # 一次最多记 1 分钟
        stats.add_time(-5)
        self.days(1)
        t = stats.add_time(1000)
        self.assertEqual((t["ms"], t["total_ms"]), (1000, 70000))
        backup.clear()
        self.assertEqual(stats.times(), {"ms": 0, "total_ms": 0, "streak": 0, "stages": {}})

    def test_time_in_each_stage(self):
        stats.add_time(2000)                                       # 开始页，只算总时长
        stats.add_time(5000, "learn")
        stats.add_time(3000, "learn")
        t = stats.add_time(4000, "review")
        self.assertEqual((t["ms"], t["stages"]), (14000, {"learn": 8000, "review": 4000}))
        self.assertEqual(stats.report()["spent"], t["stages"])
        self.assertRaises(ValueError, stats.add_time, 1000, "x")
        self.assertEqual(stats.times()["ms"], 14000)
        self.days(1)
        self.assertEqual(stats.times()["stages"], {})
        stats.add_time(1000, "check")
        backup.clear()
        self.assertEqual(stats.times()["stages"], {})

    def test_old_records_keep_their_time(self):
        self.step(study.start())
        self.days(1)
        db.run("DROP TABLE days")
        name = backup.save()
        backup.restore(name)
        self.assertEqual(stats.times(), {"ms": 0, "total_ms": 1000, "streak": 0, "stages": {}})

    def test_streak_needs_the_whole_plan(self):
        settings.save({"new_per_day": 5, "review_cap": 0})
        home = lambda: server.get("/api/home", {})["brief"]["streak"]
        def finish():
            ses = study.start()
            while ses["item"]:
                self.assertEqual(home(), self.streak)
                it = ses["item"]
                b = {"id": ses["id"], "turn": ses["turn"], "ms": 1000}
                b.update({"results": {i: True for i in ses["senses"]}} if it["step"] == "check" else {"typed": it["w"]})
                ses = server.post("/api/answer", b)["session"]
        self.streak = 0
        finish()                                    # 最后一题答完就算，不用等刷新
        self.assertEqual(stats.times()["streak"], 1)
        settings.save({"new_per_day": 9})           # 做完以后再改数量，不取消
        self.assertEqual(home(), 1)
        settings.save({"new_per_day": 5})
        self.days(1)
        self.streak = 1                             # 今天还没做完，显示到昨天为止
        finish()
        self.assertEqual(home(), 2)
        self.days(1)
        self.step(study.start())                    # 只做一题，不算
        self.assertEqual(home(), 2)
        self.days(1)
        self.assertEqual(home(), 0)

    def test_states_of_words(self):
        self.everything()
        study.mark_known("bulk")
        study._set_state("tilt", relearn=1)
        rows = {r["word"]: r for r in stats.situation()["words"]}
        self.assertEqual((rows["bulk"]["state"], rows["tilt"]["state"]), ("known", "relearn"))
        self.assertNotIn("due", rows["bulk"])
        self.assertNotIn("due", rows["tilt"])
        self.assertTrue(all(r["due"] is None for r in stats.records("tilt")["items"]))

    def test_leaving_the_error_book(self):
        w = study.start()["item"]["w"]
        self.group({("dictate", w)})
        book = lambda: [b["word"] for b in stats.table()["lists"]["book"]]
        self.assertEqual(book(), [w])
        self.group(ses=study.practice([w]))
        self.assertEqual(book(), [w])           # 随时练的不算
        for left in ([w], []):                  # 不同的两天都写对，移出
            self.days(1)
            self.group(ses=study.drill("dictate"))
            self.assertEqual(book(), left)

    def test_table(self):
        t = stats.table()
        c = t["counts"]
        self.assertEqual((c["prefix"], c["root"], c["suffix"], c["whole"], c["word"]), (9, 6, 5, 2, 28))
        row = next(r for r in t["columns"]["prefix"] if r["main"] == "in-")
        self.assertEqual({g["meaning"]: set(g["words"]) for g in row["groups"]},
                         {"向内、进入": {"inspect", "inspector", "import", "importer"}, "在…上": {"impress"}, "不": {"invisible"}})
        for rows in ("prefix", "root", "suffix"):
            for r in t["columns"][rows]:
                for w, pos, n, changed in r["words"]:
                    self.assertIn(w[pos:pos + n], [f.strip("-") for f in r["forms"]] + [r["main"].strip("-")])

    def test_screening(self):
        page = study.screen_page()
        freq = [library.get(w)["freq"] for w in page["words"]]
        self.assertEqual(freq, sorted(freq, reverse=True))
        known, unknown = page["words"][3:], page["words"][:3]
        quiz = study.screen_save(known, unknown)
        self.assertEqual(len(quiz), 2)
        for q in quiz:
            self.assertEqual(len(set(q["choices"])), 4)
            self.assertEqual(len(set(q["choices"]) & {s["zh"] for s in library.core_senses(q["word"])}), 1)
        self.assertFalse(study.screen_answer(quiz[0]["word"], "乱选")["ok"])
        self.assertEqual(study.levels()[quiz[0]["word"]], "new")
        self.assertEqual(study.screen_page()["left"], 0)
        self.assertEqual(study.overview()["unlearned"], 4)


    def test_screen_undo(self):
        page = study.screen_page()
        study.screen_save(page["words"][3:], page["words"][:3])
        study.screen_undo(page["words"])
        again = study.screen_page()
        self.assertEqual((again["words"], again["known"]), (page["words"], []))
        self.assertEqual(study.overview()["unlearned"], 28)

    def test_screen_undo_keeps_learned_words(self):
        self.group()
        w = db.one("SELECT word FROM cards")[0]
        study.screen_undo([w])
        self.assertEqual(study.state_of(w)["status"], "learning")


class Backup(Base):
    def dump(self):
        return {t: [tuple(r) for r in db.rows("SELECT * FROM " + t)] for t in ("cards", "state", "log", "part_log", "letter_log")}

    def test_clear_and_restore(self):
        settings.save({"new_per_day": 5})
        self.group()
        settings.save({"accent": "us"})
        saved = self.dump()
        name = backup.save()
        safety = backup.clear()
        self.assertEqual([len(v) for v in self.dump().values()], [0, 0, 0, 0, 0])
        self.assertEqual(settings.current()["accent"], "us")
        self.assertEqual(len(library.index.words), 28)
        for n in (name, safety):
            backup.restore(n)
            self.assertEqual(self.dump(), saved)
            self.clock += dt.timedelta(seconds=5)
        self.assertEqual(db.value("PRAGMA journal_mode"), "wal")
        self.group(ses=study.start(more=True))      # 恢复后能接着学
        db.close()
        library.load()
        self.assertGreater(len(self.dump()["log"]), len(saved["log"]))

    def test_backup_in_wal_format(self):
        """早先的备份带着 WAL 标记，所在文件夹只读时也要能恢复。"""
        self.group()
        saved, name = self.dump(), backup.save()
        self.assertEqual([f.name for f in config.BACKUP.iterdir() if ".part" in f.name], [])
        con = sqlite3.connect(str(config.BACKUP / name))
        self.assertEqual(con.execute("PRAGMA journal_mode").fetchone()[0], "delete")
        con.execute("PRAGMA journal_mode=WAL")
        con.close()
        backup.clear()
        backup.restore(name)
        self.assertEqual(self.dump(), saved)

    def test_backup_uri(self):
        """Windows 的盘符、共享文件夹，以及名字里的特殊符号，都要能打开。"""
        self.assertEqual(backup._uri("C:/备 份/a#1.db"), "file:///C:/%E5%A4%87%20%E4%BB%BD/a%231.db")
        self.assertEqual(backup._uri("//nas/share/a.db"), "file:////nas/share/a.db")
        own = TMP / "a#b?c%d" if not config.WINDOWS else TMP / "a#b%d"
        own.mkdir()
        self.addCleanup(shutil.rmtree, own, True)
        self.group()
        saved = self.dump()
        settings.save({"backup_dir": str(own)})
        name = backup.save()
        backup.clear()
        backup.restore(name)
        self.assertEqual(self.dump(), saved)

    def test_bad_backup_is_refused(self):
        self.group()
        saved = self.dump()
        config.BACKUP.mkdir(exist_ok=True)
        (config.BACKUP / "manual-2030-01-01-000000.db").write_bytes(b"garbage" * 500)
        for n in ("manual-2030-01-01-000000.db", "../data/roots.db", "nothing-1.db"):
            with self.assertRaises(Exception):
                backup.restore(n)
        self.assertEqual(self.dump(), saved)

    def test_keeps_thirty(self):
        for _ in range(33):
            backup.daily()
            self.assertIsNone(backup.daily())
            self.days(1)
        self.assertEqual(len(list(config.BACKUP.glob("roots-*.db"))), 30)

    def test_every_and_keep(self):
        """隔几天备份、留几份可以改；关掉后不自动备份，手动备份不会被清掉。"""
        settings.save({"backup_every": 3, "backup_keep": 2})
        hand, made = backup.save(), []
        for _ in range(10):
            made.append(backup.daily() is not None)
            self.days(1)
        self.assertEqual(made, [True, False, False] * 3 + [True])
        self.assertEqual(len(list(config.BACKUP.glob("roots-*.db"))), 2)
        self.assertTrue((config.BACKUP / hand).exists())
        settings.save({"backup_every": 0})
        self.days(9)
        self.assertIsNone(backup.daily())
        self.assertTrue((config.BACKUP / backup.clear()).exists())      # 清空前仍会另存
        for bad in ({"backup_every": 2}, {"backup_keep": 0}, {"backup_keep": 366}):
            with self.assertRaises(settings.BadSetting):
                settings.save(bad)

    def test_own_folder(self):
        own = TMP / "我的 备份"
        for bad in (str(own), "相对/位置", "", 5):
            with self.assertRaises(settings.BadSetting):
                settings.save({"backup_dir": bad})
        own.mkdir()
        self.addCleanup(shutil.rmtree, own, True)
        self.group()
        saved, old = self.dump(), backup.save()
        (own / "别的.db").write_bytes(b"x")
        settings.save({"backup_dir": " '%s/' " % own})
        self.assertEqual(settings.base()["backup_dir"], str(own))
        self.assertEqual(backup.listing(), [])                 # 别人的文件不列出来
        self.assertTrue((own / backup.daily()).exists())
        name = backup.save()
        backup.clear()
        settings.save({"backup_keep": 7})
        backup.restore(name)
        self.assertEqual(self.dump(), saved)
        self.assertEqual((settings.base()["backup_keep"], settings.base()["backup_dir"]), (7, str(own)))   # 恢复不改备份设置
        shutil.rmtree(own)                                     # 文件夹不见了，先存到默认位置
        self.assertTrue(backup.problem())
        self.assertTrue((config.BACKUP / backup.save()).exists())
        settings.save({"backup_dir": str(config.BACKUP)})      # 填默认位置等于用默认位置
        self.assertIsNone(settings.base()["backup_dir"])
        self.assertEqual(backup.problem(), "")
        backup.restore(old)
        self.assertEqual(self.dump(), saved)


class Audio(Base):
    def test_kinds(self):
        self.sounds = {"inspect": WAV, "import": b"<html>" + b" " * 900, "press": b"ID3"}
        self.assertEqual(audio.fetch("inspect", "uk").suffix, ".wav")
        self.assertEqual(audio.fetch("export", "uk").suffix, ".mp3")
        self.assertIsNone(audio.fetch("import", "uk"))
        self.assertIsNone(audio.fetch("press", "uk"))
        self.assertIsNone(audio.fetch("not in library", "uk"))
        self.assertIsNone(audio.fetch("export", "../x"))
        audio._download = lambda *a: self.fail("已经存在本地，不应再取")
        self.assertIsNotNone(audio.fetch("inspect", "uk"))

    def test_slow_network(self):
        old, study.AUDIO_WAIT = study.AUDIO_WAIT, -1
        try:
            path, end = self.group()
        finally:
            study.AUDIO_WAIT = old
        self.assertEqual(sorted(end["skipped"]), sorted({p[1] for p in path}))


class Http(Base):
    def setUp(self):
        super().setUp()
        self.srv = server.Server(("127.0.0.1", 0), server.Handler)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def call(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, None if body is None else json.dumps(body), headers)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, r.getheader("Content-Type"), data

    def post(self, path, body):
        s, _, d = self.call("POST", path, body, **{"X-Words": "1"})
        return s, json.loads(d)

    def test_page_types(self):
        """网页文件的类型不看系统设置，Windows 注册表被改过也能打开。"""
        old, server.mimetypes.guess_type = server.mimetypes.guess_type, lambda n: ("text/plain", None)
        self.addCleanup(setattr, server.mimetypes, "guess_type", old)
        for path, kind in (("/", "text/html"), ("/app.js", "text/javascript"), ("/style.css", "text/css")):
            self.assertEqual(self.call("GET", path)[1], kind + "; charset=utf-8")

    def test_follow(self):
        """由应用启动时，应用一退出，后台也退出。"""
        srv = server.Server(("127.0.0.1", 0), server.Handler)
        self.addCleanup(srv.server_close)
        old, server.sys.stdin = server.sys.stdin, io.TextIOWrapper(io.BytesIO(b""))
        self.addCleanup(setattr, server.sys, "stdin", old)
        threading.Timer(0.2, server.follow, [srv]).start()
        run = threading.Thread(target=srv.serve_forever, daemon=True)
        run.start()
        run.join(5)
        self.assertFalse(run.is_alive())

    def test_packed_home(self):
        """打包成应用后，学习记录不放在应用里面。"""
        old = config.PACKED, config.MAC, config.WINDOWS
        self.addCleanup(lambda: [setattr(config, k, v) for k, v in zip(("PACKED", "MAC", "WINDOWS"), old)])
        self.assertEqual(config._home(), ROOT)
        for mac, win in ((True, False), (False, True), (False, False)):
            config.PACKED, config.MAC, config.WINDOWS = True, mac, win
            self.assertEqual(config._home().name, "engWords")
            self.assertNotIn(ROOT, config._home().parents)

    def test_sound_settings(self):
        v = self.post("/api/settings", {"changes": {"key_voice": "old", "key_sound": False, "effects": False, "coll_play": True}})[1]["values"]
        self.assertEqual((v["key_voice"], v["key_sound"], v["effects"], v["coll_play"]), ("old", False, False, True))
        self.assertEqual(self.post("/api/settings", {"changes": {"key_voice": "x"}})[0], 400)
        self.assertEqual(json.loads(self.call("GET", "/api/home")[2])["settings"]["key_voice"], "old")

    def test_sound_choices(self):
        """页面上列出的每一种音效，后端都收，声音文件也都在。"""
        page = (ROOT / "web" / "fx.js").read_text("utf-8")
        listed = lambda name: re.findall(r"(\w+): '", re.search(r"const %s = \{(.*?)\};" % name, page, re.S)[1])
        voices, cues = listed("VOICE"), listed("CUE")
        self.assertEqual((len(voices), len(cues)), (9, 6))
        for key, names in (("key_voice", voices), ("effect_voice", cues)):
            for x in names:
                self.assertEqual(self.post("/api/settings", {"changes": {key: x}})[1]["values"][key], x)
            self.assertEqual(self.post("/api/settings", {"changes": {key: "x"}})[0], 400)
        old = ("mech1", "mech2", "old", "laptop")
        files = [x + (".mp3" if x in old else ".wav") for x in voices]
        files += [("" if x == "classic" else x + "-") + kind + ".wav" for x in cues for kind in ("right", "wrong")]
        for f in files:
            self.assertEqual(self.call("GET", "/sound/" + f)[0], 200, f)

    def test_only_this_machine(self):
        self.assertEqual(self.call("GET", "/api/home", Host="evil.example")[0], 403)
        self.assertEqual(self.call("POST", "/api/clear", {"confirm": "清空"})[0], 403)
        self.assertEqual(self.call("POST", "/api/start", {}, **{"X-Words": "1", "Host": "evil.example"})[0], 403)
        for p in ("/../server.py", "/%2e%2e/server.py", "/../data/roots.db", "/nothing.js"):
            self.assertEqual(self.call("GET", p)[0], 404)

    def test_pages(self):
        s, kind, d = self.call("GET", "/")
        self.assertEqual((s, kind), (200, "text/html; charset=utf-8"))
        for f in ("app.js", "style.css", "word.js", "flow.js", "card.js"):
            self.assertEqual(self.call("GET", "/" + f)[0], 200)
        for p in ("home", "word?w=contract", "table", "progress", "records?w=contract", "settings", "screen", "search?q=con",
                  "combos?w=contract&part=con-&kind=root"):
            self.assertEqual(self.call("GET", "/api/" + p)[0], 200, p)
        self.assertEqual(self.call("GET", "/api/word?w=zzz")[0], 404)
        self.assertEqual(self.call("GET", "/api/records?w=zzz")[0], 404)
        self.assertEqual(self.call("GET", "/api/audio?t=contract&a=uk")[1], "audio/mpeg")

    def test_marking_many(self):
        self.assertEqual(self.post("/api/favorite", {"words": ["bulk", "tilt"], "on": True})[0], 200)
        self.assertEqual([f["word"] for f in stats.table()["lists"]["favs"]], ["bulk", "tilt"])
        self.assertEqual(self.post("/api/known", {"words": ["bulk", "nothing"], "on": True})[0], 400)
        self.assertEqual(study.levels()["bulk"], "new")          # 有一个不对就都不改
        self.assertEqual(self.post("/api/known", {"words": ["bulk", "tilt"], "on": True})[0], 200)
        self.assertEqual((study.levels()["bulk"], study.levels()["tilt"]), ("known", "known"))

    def test_search(self):
        find = lambda q: [x["word"] for x in json.loads(self.call("GET", "/api/search?" + urllib.parse.urlencode({"q": q}))[2])]
        w = library.index.order[0]
        self.assertEqual(find(w)[0], w)
        s = library.core_senses(w)[0]
        self.assertIn(w, find(s["zh"].split("；")[0]))
        self.assertEqual(find("没有这样的意思"), [])

    def test_drill_over_http(self):
        self.assertEqual(self.post("/api/amount", {"n_quiz": 5, "quiz_step": "check", "new_per_day": 1})[0], 200)
        self.assertEqual([settings.current()[k] for k in ("n_quiz", "quiz_step", "new_per_day")], [5, "check", 50])
        self.assertEqual(self.post("/api/amount", {"n_quiz": 0})[0], 400)
        self.assertEqual(self.post("/api/drill", {"mode": "quiz"})[0], 400)
        self.assertEqual(self.post("/api/drill", {"mode": "smart"})[0], 400)
        self.assertEqual(json.loads(self.call("GET", "/api/choices")[2])["size"]["quiz"], 0)
        self.assertEqual(json.loads(self.call("GET", "/api/flash")[2]), [])

    def test_study_over_http(self):
        ses = self.post("/api/start", {})[1]["session"]
        n = 0
        while ses["item"]:
            it = ses["item"]
            s, r = self.post("/api/answer", {"id": ses["id"], "turn": ses["turn"], "ms": 5,
                             **({"results": dict.fromkeys(ses["senses"], True)} if it["step"] == "check" else {"typed": it["w"]})})
            self.assertEqual(s, 200)
            ses, n = r["session"], n + 1
        self.assertEqual(n, 5 * ses["new"])
        self.assertEqual(self.post("/api/answer", {"id": ses["id"], "turn": 0, "typed": ""})[0], 409)
        self.assertEqual(self.post("/api/settings", {"changes": {"new_per_day": 9999}})[0], 400)
        self.assertEqual(self.post("/api/clear", {"confirm": ""})[0], 400)
        self.assertEqual(self.post("/api/audio-check", {"text": "sign a contract", "accent": "uk", "ok": True})[0], 200)
        word = json.loads(self.call("GET", "/api/word?w=contract")[2])
        self.assertTrue(any(c["heard"] for x in word["senses"] for c in x["coll"]))


if __name__ == "__main__":
    unittest.main()
