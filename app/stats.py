"""单词库、单词情况两页的统计。所有数字都从作答记录现算，不另外存一份。"""
from collections import defaultdict

from . import config, db, library, settings, study


def _merged():
    """同一主形式的部件合成一行，例如 in-“向内”和 in-“不”。"""
    rows = {}
    for pid, p in library.index.parts.items():
        if library.index.by_part.get(pid):
            rows.setdefault((p["kind"], p["main"]), []).append(pid)
    return rows


def table():
    ix, level = library.index, study.levels()
    out = {"prefix": [], "root": [], "suffix": []}
    for (kind, main), ids in _merged().items():
        if kind == "base":
            continue            # 基词不计入词根
        words, seen, by_meaning = [], set(), {}
        forms = []
        for pid in ids:
            part = ix.parts[pid]
            for i, m in enumerate(part["meanings"]):
                by_meaning[(pid, i)] = {"meaning": m, "words": []}
            for w in ix.by_part[pid]:
                pos = 0
                for p in ix.words[w]["parts"]:
                    if p["part"] == pid:
                        break
                    pos += len(p["form"])
                if p["form"] not in forms:
                    forms.append(p["form"])
                if w not in seen:
                    seen.add(w)
                    words.append([w, pos, len(p["form"]), p["form"] != main.strip("-")])
                used = {s["via"].get(pid, 0) for s in ix.words[w]["senses"] if s["core"] and s["linked"]}
                for i in used:
                    by_meaning[(pid, i)]["words"].append(w)
        dash = lambda f: f + "-" if kind == "prefix" else "-" + f if kind == "suffix" else f
        groups = [g for g in by_meaning.values() if g["words"]]
        out[kind].append({"main": main, "forms": [dash(f) for f in forms if f != main.strip("-")],
                          "meanings": list(dict.fromkeys(m for pid in ids for m in ix.parts[pid]["meanings"])),
                          "words": words, "groups": groups if len(groups) > 1 else []})
    whole = []
    for w in ix.order:
        e = ix.words[w]
        if e["kind"] == "whole":
            s = library.core_senses(w)
            whole.append({"word": w, "senses": [[x["pos"], x["zh"]] for x in s], "topic": e["topic"], "freq": e["freq"],
                          "derived": [d["word"] for d in library.related(w)[1]]})
    return {"counts": {"prefix": len(out["prefix"]), "root": len(out["root"]), "suffix": len(out["suffix"]),
                       "whole": len(whole), "word": len(ix.words)},
            "columns": dict(out, whole=whole), "levels": level, "lists": _lists(settings.today()),
            "zh": {w: ix.words[w]["senses"][0]["pos"] + " " + ix.words[w]["senses"][0]["zh"] for w in ix.order}}


def _streak(days, today):
    d = today if today in days else today - 1
    n = 0
    while d in days:
        n, d = n + 1, d - 1
    return n


def goal_met(o):
    """今天的新词和复习都做完，手上也没有没做完的一轮。完成以后又加的一轮不算在内。"""
    if o["new_left"] or o["review_left"]:
        return False
    met = db.value("SELECT done FROM days WHERE day=?", (settings.today(),), default=0)
    return not any(s and s["queue"] and not (met and s["extra"]) for s in map(study._load, ("main", "review")))


def settle_day(o=None):
    """今天的目标完成了就记下来，返回现在是不是完成。记下以后再改数量或加练，都不取消。"""
    met = goal_met(o or study.overview())
    if met:
        db.run("INSERT INTO days(day, done) VALUES(?, 1) ON CONFLICT(day) DO UPDATE SET done=1", (settings.today(),))
    return met


STAGES = ("learn", "dictate", "recall", "check", "review", "practice", "phone")


def add_time(ms, stage=None):
    """学习页每隔几秒报一次停留的时间。stage 是正在做的环节；停在开始页和总结页时没有，只算进总时长。"""
    if stage is not None and stage not in STAGES:
        raise ValueError("没有这个环节")
    ms = min(max(int(ms), 0), 60000)
    db.run("INSERT INTO days(day, ms) VALUES(?, ?) ON CONFLICT(day) DO UPDATE SET ms=ms+excluded.ms", (settings.today(), ms))
    if stage:
        db.run("INSERT INTO stage_time VALUES(?, ?, ?) ON CONFLICT(day, stage) DO UPDATE SET ms=ms+excluded.ms", (settings.today(), stage, ms))
    return times()


def times():
    today = settings.today()
    days = db.rows("SELECT * FROM days")
    return {"ms": sum(r["ms"] for r in days if r["day"] == today), "total_ms": sum(r["ms"] for r in days),
            "streak": _streak({r["day"] for r in days if r["done"]}, today),
            "stages": dict(db.rows("SELECT stage, ms FROM stage_time WHERE day=?", (today,)))}


def brief():
    """顶栏小卡片：今天和累计的学习情况。"""
    level = study.levels()
    return dict(times(), learned=sum(level[w] != "new" for w in library.index.order), words=len(library.index.order))


STEPS = ("follow", "spell", "dictate", "recall", "check")        # 复习是先辨义


def report():
    """今日总结：今天学过的全部内容，从作答记录现算。
    stages 每个阶段一行：几个单词，几个第一次就做对，写错几个字母，用了多久；words 是有错的单词。"""
    today, o = settings.today(), study.overview()
    letters = defaultdict(list)
    for x in db.rows("SELECT x.log_id, x.pos, x.want, x.got FROM letter_log x JOIN log l ON l.id = x.log_id WHERE l.day=? ORDER BY x.rowid", (today,)):
        letters[x["log_id"]].append([x["pos"], x["want"], x["got"]])
    rows, bad, redo = {}, {}, {}
    for r in db.rows("SELECT * FROM log WHERE day=? ORDER BY id", (today,)):
        w, step, mine = r["word"], r["step"], letters.get(r["id"], [])
        if step == "follow":
            redo[w] = not r["first"]                # 重练是先跟写再拼写，拼写跟着跟写算
        again = step in ("follow", "spell") and redo.get(w, r["mode"] == "review")
        part = "redo" if again or step == "check" and not r["first"] else {"relearn": "new"}.get(r["mode"], r["mode"])
        row = rows.setdefault((part, step), {"part": part, "step": step, "ms": 0, "letters": 0, "ok": {}})
        row["ms"] += r["ms"]
        ok = not mine if step == "follow" else bool(r["ok"])
        seen = row["ok"].setdefault(w, {})          # 只看第一次；自测一个单词有几个词义，都认识才算对
        if r["card"] not in seen:
            seen[r["card"]] = ok
            row["letters"] += len(mine)             # 和正确率一样，后面重复练习的不算
        if step != "follow" and w in library.index.words and (mine or not ok):
            x = bad.setdefault(w, {"steps": [], "letters": []})
            x["letters"] += mine
            if step not in x["steps"]:
                x["steps"].append(step)
    order = ("new", "review", "phone", "practice", "redo")
    stages = [dict(v, n=len(v["ok"]), ok=sum(all(x.values()) for x in v["ok"].values()))
              for k, v in sorted(rows.items(), key=lambda kv: (order.index(kv[0][0]), kv[0] != ("review", "check"), STEPS.index(kv[0][1])))]
    words = []
    for w, x in bad.items():
        s, st = library.get(w)["senses"][0], study.state_of(w)
        words.append(dict(x, word=w, pos=s["pos"], zh=s["zh"], fav=bool(st["fav"])))
    return {"new": o["new_done"], "relearned": o["relearned"], "reviewed": o["reviewed"], "met": goal_met(o),
            "more": bool(study._fresh(settings.current())) or o["relearn_waiting"] > 0 or o["due"] > 0,
            "all": not o["unlearned"] and not o["relearn_waiting"], "ms": times()["ms"], "spent": times()["stages"], "stages": stages, "words": words}


def situation():
    """单词情况：每个单词一行。到期取最早的一项，难度取最难的一项，遗忘次数相加。"""
    ix, today, level = library.index, settings.today(), study.levels()
    cards, state = defaultdict(list), {r["word"]: r for r in db.rows("SELECT * FROM state")}
    for r in db.rows("SELECT * FROM cards"):
        cards[r["word"]].append(r)
    seen = dict(db.rows("SELECT word, MAX(day) FROM log GROUP BY word"))
    # 正确率只算第一次作答；跟写和练习不算
    marks = {r["word"]: (r["ok"], r["n"]) for r in db.rows("""SELECT word, SUM(ok) ok, COUNT(*) n FROM log
             WHERE first=1 AND step != 'follow' AND mode != 'practice' GROUP BY word""")}
    # 听写、默写写错了几个字母，练习时写错的也算
    miss = dict(db.rows("""SELECT l.word, COUNT(*) FROM letter_log x JOIN log l ON l.id = x.log_id
             WHERE l.step IN ('dictate','recall') GROUP BY l.word"""))
    out = []
    for w in ix.order:
        e, st = ix.words[w], state.get(w)
        row = {"word": w, "senses": [[s["pos"], s["zh"]] for s in library.core_senses(w)], "kind": e["kind"], "freq": e["freq"], "state": level[w]}
        if w in seen:
            row.update(last=config.day_text(seen[w]), ago=today - seen[w])
        if w in marks:
            row["ok"], row["n"] = marks[w]
        if w in miss:
            row["miss"] = miss[w]
        if st and st["fav"]:
            row["fav"] = 1
        ids = library.card_ids(w)
        mine = [c for c in cards.get(w, []) if c["id"] in ids]
        if mine:
            row["lapses"] = sum(c["lapses"] for c in mine)
            hard = [c["d"] for c in mine if c["d"] is not None]       # 更新词库时新加的意思还没考过，没有难度
            if hard:
                row["d"] = round(max(hard), 1)
            if st and st["status"] == "learning":
                if st["relearn"] is not None:
                    row["state"] = "relearn"
                else:
                    row["due"] = min(c["due"] for c in mine) - today       # 还有几天，负数是逾期
        out.append(row)
    return {"words": out}


def records(word):
    """一个单词的记录。items 每个词义一项，拼写一项；write 是听写、默写各写了几次，错了哪些字母。"""
    if word not in library.index.words:
        raise KeyError(word)
    today, st = settings.today(), study.state_of(word)
    cards = {r["id"]: r for r in db.rows("SELECT * FROM cards WHERE word=?", (word,))}
    active = st["status"] == "learning" and st["relearn"] is None
    names = [(s["id"], s["pos"] + " " + s["zh"]) for s in library.core_senses(word)] + [(word + "#spell", "拼写")]
    items = [{"name": name, "due": c["due"] - today if active else None, "ivl": c["ivl"], "d": None if c["d"] is None else round(c["d"], 1), "reps": c["reps"], "lapses": c["lapses"]}
            for i, name in names for c in [cards.get(i)] if c]
    write = []
    for r in db.rows("SELECT step, COUNT(*) n, SUM(1-ok) wrong FROM log WHERE word=? AND step IN ('dictate','recall') GROUP BY step ORDER BY step", (word,)):
        letters = [list(x) for x in db.rows("""SELECT x.pos, x.want, x.got, COUNT(*) FROM letter_log x JOIN log l ON l.id = x.log_id
                   WHERE l.word=? AND l.step=? GROUP BY x.pos, x.got ORDER BY x.pos, COUNT(*) DESC""", (word, r["step"]))]
        write.append({"step": r["step"], "n": r["n"], "wrong": r["wrong"], "letters": letters})
    return {"items": items, "write": write}


def _lists(today):
    """单词库里的三个清单：错词本、易忘词义、收藏。前两个看近 30 天。"""
    ix, since = library.index, today - 30
    first = lambda w: {"word": w, "senses": [[s["pos"], s["zh"]] for s in library.core_senses(w)]}
    senses = []
    for r in db.rows("""SELECT card, word, SUM(1-ok) wrong, COUNT(*) n FROM log
                        WHERE step='check' AND first=1 AND day > ? GROUP BY card HAVING wrong > 0 ORDER BY wrong DESC, n""", (since,)):
        s = next((s for s in (ix.words.get(r["word"]) or {"senses": []})["senses"] if s["id"] == r["card"]), None)
        if s:
            senses.append({"word": r["word"], "senses": [[s["pos"], s["zh"]]], "wrong": r["wrong"], "total": r["n"]})

    # 错词本：写错过，且之后还没有连续写对两次（重来的那次不算）
    streak, wrong = {}, defaultdict(int)
    for r in db.rows("SELECT word, ok, first FROM log WHERE step IN ('dictate','recall') AND day > ? ORDER BY id", (since,)):
        if not r["ok"]:
            wrong[r["word"]] += 1
            streak[r["word"]] = 0
        elif r["word"] in streak and r["first"]:
            streak[r["word"]] += 1
    book = [dict(first(w), wrong=wrong[w]) for w, n in streak.items() if n < 2 and w in ix.words]
    book.sort(key=lambda x: -x["wrong"])
    favs = [first(r[0]) for r in db.rows("SELECT word FROM state WHERE fav=1 ORDER BY word") if r[0] in ix.words]
    return {"book": book, "senses": senses, "favs": favs}
