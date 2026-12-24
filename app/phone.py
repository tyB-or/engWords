"""手机页面用的内容：刷单词、看单词、单词库。手机上没有拼写。"""
import random

from . import config, db, library, settings, stats, study

BATCH = 50           # 一次最多刷多少个单词
SCOPES = ("due", "preview", "today", "wrong", "favs")


def _items(scope):
    """这个范围里的内容：(单词, 要看哪几个词义)。"""
    core = lambda ws: [(w, [s["id"] for s in library.core_senses(w)]) for w in ws]
    if scope == "due":
        out = {}
        for w, sid in study.phone_due():
            out.setdefault(w, []).append(sid)
        return list(out.items())
    if scope == "preview":
        return core(study.phone_preview())
    if scope == "today":
        return core(study.phone_today())
    lists = stats._lists(settings.today())
    if scope == "favs":
        return core(x["word"] for x in lists["favs"])
    if scope == "wrong":          # 写错的考全部意思，只是忘了意思的考忘了的那几个
        out = dict(core(x["word"] for x in lists["book"]))
        for r in _forgotten():
            w = r.rsplit("#", 1)[0]
            if r not in out.setdefault(w, []):
                out[w].append(r)
        return list(out.items())
    raise ValueError("没有这个范围")


def _forgotten():
    rows = db.rows("SELECT DISTINCT card FROM log WHERE step='check' AND first=1 AND ok=0 AND day > ?", (settings.today() - 30,))
    return [r[0] for r in rows if r[0] and r[0] in {s["id"] for s in (library.get(r[0].rsplit("#", 1)[0]) or {"senses": []})["senses"] if s["core"]}]


def home():
    s, brief = settings.current(), stats.brief()
    count = {}
    for k in SCOPES:
        items = _items(k)
        count[k] = [len(items), sum(len(ids) for _, ids in items)]
    return {"day": config.day_text(settings.today()), "count": count, "batch": BATCH, "ms": brief["stages"].get("phone", 0), "today_ms": brief["ms"],
            "accent": s["accent"], "rate": s["rate"], "autoplay": s["autoplay"], "first": library.index.order[0] if library.index.order else None}


def deck(scope):
    """取出要刷的卡片。预习一个单词一张，其余一个意思一张。"""
    items = _items(scope)
    if scope in ("wrong", "favs"):
        random.shuffle(items)
    now, left = items[:BATCH], items[BATCH:]
    if scope == "preview":
        cards = [_card(w) for w, _ in now]
    else:
        cards = [_card(w, [i], (n + 1, len(ids))) for w, ids in now for n, i in enumerate(ids)]
    return {"cards": [c for c in cards if c], "left": len(left)}


def _card(word, ids=None, nth=(1, 1)):
    w = library.get(word)
    if not w:
        return None
    senses = [s for s in w["senses"] if (s["core"] if ids is None else s["id"] in ids)]
    if not senses:
        return None
    reps = {r["id"]: r["reps"] for r in db.rows("SELECT id, reps FROM cards WHERE word=?", (word,))}
    return {"id": senses[0]["id"] if ids else word, "word": word, "whole": w["kind"] == "whole", "fav": bool(study.state_of(word)["fav"]), "nth": nth, "also": library.also(word),
            "parts": [_part(p, senses) for p in w["parts"]],
            "senses": [dict(_sense(word, s), drill=library.drill(s, reps.get(s["id"]) or 0)) for s in senses]}


def _part(p, senses):
    part = library.index.parts[p["part"]]
    used = [part["meanings"][min(s["via"].get(p["part"], 0), len(part["meanings"]) - 1)] for s in senses if s["linked"]] or part["meanings"][:1]
    return {"part": p["part"], "form": p["form"], "kind": part["kind"], "main": part["main"], "meaning": "、".join(dict.fromkeys(used)),
            "words": len(library.index.by_part[p["part"]])}


def _sense(word, s):
    near = lambda xs: [{"w": x["w"], "pos": x["pos"], "zh": x["zh"], "known": x["w"] in library.index.words} for x in xs]
    return {"id": s["id"], "pos": s["pos"], "zh": s["zh"], "uk": s["uk"], "us": s["us"], "core": s["core"], "derive": s["derive"] if s["linked"] else "",
            "coll": [{"en": c["en"], "zh": c["zh"], "at": library.locate(word, c["en"], s["pos"])[0]} for c in s["coll"]],
            "syn": near(s["syn"]), "ant": near(s["ant"]), "forms": s["forms"]}


def word(name):
    w = library.get(name)
    if w is None:
        raise KeyError(name)
    levels, st, turn = study.levels(), study.state_of(name), library.turn(name)
    link = lambda x: {"w": x["word"], "pos": x["pos"], "zh": x["zh"], "known": x["word"] in library.index.words}
    return {"word": name, "whole": w["kind"] == "whole", "level": levels[name], "fav": bool(st["fav"]), "prev": turn["prev"], "next": turn["next"],
            "parts": [_part(p, w["senses"]) for p in w["parts"]], "senses": [_sense(name, s) for s in w["senses"]], "also": library.also(name),
            "family": [dict(d, level=levels.get(d["word"])) for d in library.family(name) if not d["self"]],
            "same": [link(x) for x in library.related(name)[0]],
            "confuse": [dict(x, known=x["w"] in library.index.words) for x in w["confuse"]],
            "notes": [[k, w[f]] for k, f in (("起源", "origin"), ("背景", "background"), ("单词分析", "analysis"), ("记忆线索", "tip")) if w[f]]}


def part(pid):
    p = library.index.parts.get(pid)
    if p is None:
        raise KeyError(pid)
    levels = study.levels()
    return {"kind": p["kind"], "main": p["main"], "meanings": p["meanings"], "origin": p["origin"],
            "words": [[w, _short(w), levels[w]] for w in library.index.by_part[pid]]}


def _short(w):
    s = library.get(w)["senses"][0]
    return s["pos"] + " " + s["zh"]


def words():
    """单词库：每个单词一行，[单词, 主要意思, 学习状态, 收藏, 错词]。"""
    levels, lists = study.levels(), stats._lists(settings.today())
    fav, bad = {x["word"] for x in lists["favs"]}, {x["word"] for x in lists["book"] + lists["senses"]}
    return {"words": [[w, _short(w), levels[w], int(w in fav), int(w in bad)] for w in library.index.order]}
