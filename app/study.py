"""学习流程：安排每一组学什么、判断对错、更新排期。

一轮 = 新词 + 复习，每个环节都是全部单词做完，再进下一个：
  新词  新学（7 个一组，跟写、拼写）→ 听写 → 默写 → 辨义。
        每个环节结束时，错词重新跟写、拼写，又错的再来，直到没有错词；想不起来的意思也再考，直到记得。
  复习  第 1 轮辨义；第 2 轮起先默写、再辨义，只做上一轮没过的词，直到没有错的。
        意思记得、拼写到期的词从第 2 轮加入，只默写。
积压挪回的“重学”词排在新词最前面。
每次作答都在一个事务里写入，刷新或重启后从同一题继续。
"""
import json
import random
import time
import unicodedata
import uuid

from . import audio, backup, config, db, fsrs, library, settings

GROUP = 7
SMALL = 4          # 同主题的词少于这个数时，再加别的主题的词
MAX_MS = 120000    # 单题用时最多记 2 分钟，离开座位不算
KNOWN_IVL = 21     # 间隔达到 21 天算掌握
RATIO = 3          # 每轮的复习最多是新词的几倍
SLOTS = ("practice", "weak", "review", "main")      # 随时练、薄弱专练、只复习、智能学习（只学新词也在这里），各存各的进度
WEAK = ("dictate", "recall", "check")       # 听写常错、默写常错、辨义常错
WEAK_DAYS = 30     # 常错看近 30 天
AUDIO_WAIT = 8     # 网络慢时，一次最多等发音 8 秒


# ---------- 读取状态 ----------

def state_of(word):
    r = db.one("SELECT * FROM state WHERE word=?", (word,))
    return dict(r) if r else {"word": word, "status": "new", "learned": None, "relearn": None,
                              "known_by": None, "fav": 0, "screened": 0}


def _set_state(word, **kw):
    db.run("INSERT OR IGNORE INTO state(word) VALUES(?)", (word,))
    db.run("UPDATE state SET %s WHERE word=?" % ",".join(k + "=?" for k in kw), (*kw.values(), word))


def levels():
    """每个单词的进度：new 未学、learning 学习中、known 已掌握。"""
    ivl = {}
    for r in db.rows("SELECT id, word, ivl FROM cards"):
        ivl.setdefault(r["word"], {})[r["id"]] = r["ivl"]
    out = dict.fromkeys(library.index.order, "new")
    for r in db.rows("SELECT word, status, relearn FROM state WHERE status != 'new'"):
        w = r["word"]
        if w not in out:
            continue
        if r["status"] == "known":
            out[w] = "known"
        else:
            mine = ivl.get(w, {})
            done = r["relearn"] is None and all((mine.get(c) or 0) >= KNOWN_IVL for c in library.card_ids(w))
            out[w] = "known" if done else "learning"
    return out


def due_words(day):
    """到期的单词 -> 到期的卡。等待重学的词不算在内。"""
    out = {}
    for r in db.rows("""SELECT c.* FROM cards c JOIN state t ON t.word = c.word
                        WHERE c.due <= ? AND t.status = 'learning' AND t.relearn IS NULL""", (day,)):
        w = r["word"]
        if w in library.index.words and r["id"] in library.card_ids(w):
            out.setdefault(w, []).append(dict(r))
    return out


def phoned(day):
    """今天在手机上刷过的到期单词 -> 是不是都记得。"""
    return {r[0]: bool(r[1]) for r in db.rows("SELECT word, MIN(ok) FROM log WHERE day=? AND mode='phone' GROUP BY word", (day,))}


def due_today(day):
    """电脑上今天要复习的单词 -> 到期的卡。手机上选了不记得的，当天要在电脑上默写，算作拼写到期。"""
    due = due_words(day)
    for r in db.rows("""SELECT p.word FROM log p JOIN state t ON t.word = p.word
                        WHERE p.day = ? AND p.mode = 'phone' AND p.ok = 0 AND t.status = 'learning' AND t.relearn IS NULL
                        AND NOT EXISTS (SELECT 1 FROM log l WHERE l.word = p.word AND l.day = p.day AND l.mode IN ('review','weak')
                                        AND l.step = 'recall' AND l.id > p.id)""", (day,)):
        w = r["word"]
        if w in library.index.words and not any(c["id"] == w + "#spell" for c in due.get(w, [])):
            due.setdefault(w, []).append({"id": w + "#spell", "word": w, "due": day})
    return due


def reviewed_words(day, due=None):
    """今天复习过的单词。手机上刷过、电脑上还要写的，写完才算。"""
    due = due_today(day) if due is None else due
    return _done(day, "review") | {w for w in phoned(day) if w not in due}


def _oldest(due, day):
    """复习的先后：手机上刷过、还没写的在最前，其余到期久的在前。"""
    first = phoned(day)
    return sorted(due, key=lambda w: (w not in first, min(c["due"] for c in due[w]), w))


def relearn_words():
    return [r["word"] for r in db.rows("SELECT word FROM state WHERE relearn IS NOT NULL AND status='learning' ORDER BY relearn, word")
            if r["word"] in library.index.words]


def _done(day, mode, step=None):
    sql = "SELECT DISTINCT word FROM log WHERE day=? AND mode=?"
    args = [day, mode]
    if step:
        sql += " AND step=?"
        args.append(step)
    return {r[0] for r in db.rows(sql, args)}


def started_new(day):
    return _done(day, "new", "recall")


def used_up(day):
    """今天用掉的新词名额：学过的、重学的，和新学以后才标为已掌握、不再补的。"""
    return started_new(day) | _done(day, "relearn", "recall") | _passed(day)


def _passed(day):
    raw = db.value("SELECT data FROM sessions WHERE kind='passed'")
    x = json.loads(raw) if raw else None
    return set(x["words"]) if x and x["day"] == day else set()


def _set_passed(day, words):
    db.run("INSERT OR REPLACE INTO sessions VALUES('passed',?)", (json.dumps({"day": day, "words": sorted(words)}),))


# ---------- 今天的安排 ----------

def overview():
    s, day = settings.current(), settings.today()
    main = _load("main")
    if not (main and main["queue"]):
        settle_backlog()        # 当天复习一做完就挪，页面上的数字和实际安排才一致
    due = due_today(day)
    reviewed = reviewed_words(day, due)
    cap = s["review_cap"]
    left = len(due) if not cap else min(len(due), max(0, cap - len(reviewed)))
    todo = len([w for w in due if w not in reviewed])      # 自测过、还差默写的词已算在 reviewed 里
    goal = len(reviewed) + (todo if not cap else min(todo, max(0, cap - len(reviewed))))
    waiting = relearn_words()
    fresh = _fresh(s)
    new, again = started_new(day), _done(day, "relearn", "recall")
    quota = max(0, s["new_per_day"] - len(used_up(day)))
    return {
        "day": config.day_text(day), "due": len(due), "review_left": left, "reviewed": len(reviewed), "review_goal": goal,
        "backlog": max(0, todo - max(0, cap - len(reviewed))) if cap else 0,
        "relearn_waiting": len(waiting), "relearned": len(again), "new_done": len(new),
        "new_left": min(quota, len(waiting) + len(fresh)), "new_per_day": s["new_per_day"], "review_cap": cap,
        "session": bool(main and main["queue"]), "words": len(library.index.words),
        "unlearned": len(_unlearned()),
    }


def _unlearned():
    busy = {r[0] for r in db.rows("SELECT word FROM state WHERE status != 'new'")}
    return [w for w in library.index.order if w not in busy]


def _fresh(s):
    out = _unlearned()
    if s["mix"] != "both":
        out = [w for w in out if library.index.words[w]["kind"] == s["mix"]]
    return out


def settle_backlog():
    """当天复习完之后，积压超过设定数量就把到期最久的单词挪回新词。"""
    s, day = settings.current(), settings.today()
    if s["backlog_limit"] is None or not s["review_cap"]:
        return []
    due, seen = due_today(day), phoned(day)
    if len(reviewed_words(day, due)) < s["review_cap"] and due:
        return []
    oldest = [w for w in _oldest(due, day) if w not in seen]
    moved = oldest[:max(0, len(due) - s["backlog_limit"])]
    with db.tx():
        for w in moved:
            _set_state(w, relearn=min(c["due"] for c in due[w]))
    return moved


# ---------- 分组 ----------

def _groups(words):
    """每 7 个一组，只看数量，不管是不是同一个词根、整词还是可拆。"""
    return [list(words[i:i + GROUP]) for i in range(0, len(words), GROUP)]


def _cluster(words, limit):
    """选词时把同词根的词排在一起。"""
    groups = {}
    for w in words:
        groups.setdefault(library.group_key(w), []).append(w)
    return [w for g in groups.values() for w in g][:limit]


def _near(a, b):
    """拼写只差一两个字母。"""
    if abs(len(a) - len(b)) > 1 or a[0] != b[0]:
        return False
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1] <= (1 if len(a) < 6 else 2)


def _clash(a, b):
    """近义词和形近词不放在同一组整词里。"""
    wa, wb = library.get(a), library.get(b)
    names = lambda w: {x["w"] for s in w["senses"] for x in s["syn"]} | {x["w"] for x in w["confuse"]}
    return b in names(wa) or a in names(wb) or _near(a, b)


def _pick_new(s, day, limit, taken=()):
    """选一组新词。taken 是这一轮前面已经选好的词。"""
    fresh = [w for w in _fresh(s) if w not in taken]
    unlearned = set(_unlearned()) - set(taken)
    split = [w for w in fresh if library.index.words[w]["kind"] == "split"]
    whole = [w for w in fresh if library.index.words[w]["kind"] == "whole"]
    # bulky 这类词等 bulk 学过再学
    ready = [w for w in split if not any(library.index.parts[p]["kind"] == "base" and library.index.parts[p]["main"] in unlearned
                                         for p in library.index.sig[w])]
    split = ready or (split if not whole else [])
    kinds = [library.index.words[w]["kind"] for w in started_new(day) | set(taken) if w in library.index.words]
    n_split, n_whole = kinds.count("split"), kinds.count("whole")
    want_whole = 3 * n_split > 7 * n_whole
    if whole and split:
        # 可拆 : 整词约 7 : 3，按今天的总数先分好名额，哪一类学满了就学另一类
        total = len(kinds) + limit
        whole_left = round(total * 0.3) - n_whole
        split_left = limit - whole_left
        want_whole = split_left <= 0 or (want_whole and whole_left > 0)
        limit = min(limit, whole_left if want_whole else split_left)
    if whole and (want_whole or not split):
        picked = []
        for w in whole:
            if library.group_key(w) == library.group_key(whole[0]) and not any(_clash(w, x) for x in picked):
                picked.append(w)
        if len(picked) < SMALL:
            picked += [w for w in whole if w not in picked and not any(_clash(w, x) for x in picked)][:GROUP - len(picked)]
        return picked[:min(GROUP, limit)]
    return _cluster(split, min(GROUP, limit))


def start(mode="smart", more=False):
    """继续没学完的一轮；没有就安排下一轮。没有可学的返回 None。
    smart 先新词后复习，review 只复习；more 是今天的新词学完后再加一轮。
    new 只学新词，和 smart 是同一轮，学完新词就停，换来换去进度都在。"""
    if mode not in ("smart", "new", "review"):
        raise ValueError("没有这种练习")
    backup.daily()
    with db.tx():
        s, day = settings.current(), settings.today()
        for x in ("practice", "weak") + (("review",) if mode == "smart" else ()):
            db.run("DELETE FROM sessions WHERE kind=?", (x,))
        refit()
        main, slot = _load("main"), "review" if mode == "review" else "main"
        main = main if main and main["queue"] else None
        if main and main["part"] == "review" and mode == "new":
            if not _new_words(s, day, _quota(s, day, more)[0])[0]:
                return None
            _save(dict(main, slot="review", mode="review"))     # 复习到一半又来学新词：剩下的留给“只复习”
            main = None
        if mode == "review":            # 智能学习正好做到复习，就接着做
            old = main if main and main["part"] == "review" else _load("review")
        else:
            old = main
            if old and "new" in (mode, old["mode"]):
                old["mode"] = mode
        if old and old["queue"]:
            return view(_use(old))
        settle_backlog()
        full = 0 < s["review_cap"] <= len(reviewed_words(day))        # 只复习：当天的量做满以后再加一份
        quota, extra = (0, full) if mode == "review" else _quota(s, day, more)
        words, waiting = _new_words(s, day, quota)
        groups = _groups(words)
        review = _review_words(s, day, extra)
        if not groups and (mode == "new" or not review):
            return None
        return view(_open(slot, mode, groups, review, waiting, extra))


def _quota(s, day, more):
    """这一轮学几个新词；第二项表示是不是学完以后又加的一轮。"""
    quota = s["new_per_day"] - len(used_up(day))
    if quota <= 0 and more:
        return s["new_per_day"] or 10, True
    return max(0, quota), False


def _review_words(s, day, extra=False):
    """这一轮复习哪些词。extra 是当天的复习量做满以后又加的，最多再加一份。"""
    due = due_today(day)
    left = len(due) if not s["review_cap"] else s["review_cap"] - len(reviewed_words(day, due))
    if extra and left <= 0:
        left = s["review_cap"]
    return _oldest(due, day)[:max(0, min(left, RATIO * s["new_per_day"] or 30))]


def _new_words(s, day, quota, have=()):
    """再选 quota 个新词；第二项是其中要重学的词。have 是这一轮已有的词。"""
    if quota <= 0:
        return [], []
    quota += len(have)
    waiting = [w for w in relearn_words() if w not in have][:quota - len(have)]
    taken = list(have) + waiting
    # 旧版留下的没学完的一组，先接着学
    new = set(_unlearned())
    rest = [w for w in _leftover() if w in new][:quota - len(taken)]
    while len(taken) + len(rest) < quota or rest:
        picked = rest or _pick_new(s, day, quota - len(taken), taken)
        rest = []
        if not picked:
            break
        taken += picked
    return taken[len(have):], waiting


def _plan(s):
    return [s["new_per_day"], s["review_cap"], GROUP]


def refit():
    """改了每天新词或复习数量后，正在学的一轮跟着变：没开始的词减掉或补上，已经写过的词保留。
    新词都跟写、拼写完以后不再改，加的数量算到下一轮。"""
    with db.tx():
        _refit()


def _refit():
    s, day, ses = settings.current(), settings.today(), _load("main")
    if not ses or not ses["queue"] or ses["plan"] == _plan(s):
        return
    before, ses["plan"] = (ses["new"], ses["review"]), _plan(s)
    if "review:check" in ses["phases"]:
        ses["review"] = [w for w in _review_words(s, day, ses["extra"]) if w not in ses["new"]]
    if "new:dictate" in ses["phases"] and not ses["queue"][0]["redo"]:
        _fit_new(ses, s, day)
    if not ses["new"] + ses["review"]:
        db.run("DELETE FROM sessions WHERE kind='main'")
        return
    _advance(ses)
    if before != (ses["new"], ses["review"]):
        ses["turn"] += 1        # 别的窗口里还开着的旧题作废
        db.run("DELETE FROM sessions WHERE kind='undo'")
    _save(ses)
    audio.prefetch(ses["new"] + ses["review"], s["accent"])


def _fit_new(ses, s, day):
    done = used_up(day) - set(ses["new"])
    want = max(0, s["new_per_day"] - (0 if ses["extra"] else len(done)))
    todo = [i["w"] for i in ses["queue"] if i["step"] == "follow"]
    begun = [w for w in ses["new"] if w not in todo]
    keep = set(begun + todo[:max(0, want - len(begun))])
    groups = [g for g in ([w for w in g if w in keep] for g in ses["groups"]) if g]
    more, waiting = _new_words(s, day, want - len(keep), [w for g in groups for w in g])
    left = [i for i in ses["queue"] if i["w"] in keep]
    # 学完的组和正在学的一组不动，正在学的不满一组就补满；后面的重新分组
    at = next((n for n, g in enumerate(groups) if left and left[0]["w"] in g), len(groups))
    mid = at < len(groups) and bool(set(groups[at]) & set(begun))
    head, tail = groups[:at + mid], [w for g in groups[at + mid:] for w in g] + more
    add = []
    if mid and left[0]["step"] == "follow":
        n = max(0, GROUP - len(head[-1]))
        add, tail = tail[:n], tail[n:]
        head[-1] = head[-1] + add
    ses["groups"] = head + _groups(tail)
    ses["new"] = [w for g in ses["groups"] for w in g]
    ses["waiting"] = [w for w in ses["waiting"] if w in keep] + waiting
    items = _learn(ses["groups"])
    find = {(i["w"], i["step"]): i for i in items}
    mine = set(head[-1]) - set(add) if mid else set()
    ses["queue"] = [find[w, step] for step in LEARN
                    for w in [i["w"] for i in left if i["step"] == step and i["w"] in mine] + add]
    ses["queue"] += [i for i in items if i["w"] in tail]
    ses["batch"] = None


def _refill(ses):
    """新学时标为已掌握，马上补上同样多的新词。到听写以后就不补。"""
    s, day = settings.current(), settings.today()
    if "new:dictate" not in ses["phases"]:
        return
    if not (ses["queue"] and ses["queue"][0]["redo"]):
        return _fit_new(ses, s, day)
    # 正在重练错词：补的词另起一组，排在重练后面
    done = used_up(day) - set(ses["new"])
    want = s["new_per_day"] - (0 if ses["extra"] else len(done))
    more, waiting = _new_words(s, day, want - len(ses["new"]), ses["new"])
    ses["groups"] += _groups(more)
    ses["new"] += more
    ses["waiting"] += waiting
    ses["queue"] += [i for i in _learn(ses["groups"]) if i["w"] in more]


def _leftover():
    raw = db.value("SELECT data FROM sessions WHERE kind='main'")
    ses = json.loads(raw) if raw else {}
    if "phases" in ses or ses.get("mode") != "new":
        return []
    return list(dict.fromkeys(i["w"] for i in ses["queue"]))


# ---------- 薄弱专练、随机抽查 ----------

def learned_words():
    """学过、正常排期的单词。"""
    return [r[0] for r in db.rows("SELECT word FROM state WHERE status='learning' AND relearn IS NULL ORDER BY word") if r[0] in library.index.words]


def often_wrong(step):
    """近 30 天这个环节第一次作答答错过的，错得多的在前。答错以后，不同的两天都答对就移出。
    听写、默写一个单词一项，辨义一个意思一项。随时练的不算。"""
    seen, key = {}, "card" if step == "check" else "word"
    for r in db.rows("SELECT word, card, day, ok FROM log WHERE step=? AND first=1 AND mode != 'practice' AND day > ? ORDER BY id",
                     (step, settings.today() - WEAK_DAYS)):
        x = seen.setdefault(r[key], {"word": r["word"], "id": r["card"], "bad": 0, "n": 0, "good": set()})
        x["n"] += 1
        if r["ok"]:
            x["good"].add(r["day"])
        else:
            x["bad"], x["good"] = x["bad"] + 1, set()
    core = lambda x: x["word"] in library.index.words and (step != "check" or x["id"] in library.card_ids(x["word"]))
    out = [dict(x, good=len(x["good"])) for x in seen.values() if x["bad"] and len(x["good"]) < 2 and core(x)]
    return sorted(out, key=lambda x: (-x["bad"], -x["bad"] / x["n"]))


def weak(step):
    """薄弱专练练哪些单词，一个单词一项。已掌握的、等着重学的不练。ids 是辨义时忘过的意思，slip 是最常写错的字母。"""
    learned, out = set(learned_words()), {}
    for x in often_wrong(step):
        if x["word"] in learned:
            y = out.setdefault(x["word"], {"word": x["word"], "bad": x["bad"], "n": x["n"], "ids": []})
            if step == "check":
                y["ids"].append(x["id"])
    if step != "check":
        for r in db.rows("""SELECT l.word, x.want, x.got, COUNT(*) FROM letter_log x JOIN log l ON l.id = x.log_id
                            WHERE l.step=? AND l.first=1 AND l.mode != 'practice' AND l.day > ? GROUP BY l.word, x.want, x.got ORDER BY COUNT(*) DESC, MIN(l.id), x.pos""",
                         (step, settings.today() - WEAK_DAYS)):
            if r["word"] in out:
                out[r["word"]].setdefault("slip", [r["want"], r["got"]])
    return list(out.values())


def drill(mode, count=None, fresh=False):
    """薄弱专练（dictate、recall、check，会改排期）和随机抽查（quiz，不改）。count 是练多少个，None 是全部。
    同一种还没练完就接着练，fresh 是不接着，重新选词。"""
    s = settings.current()
    slot, kind = ("practice", "quiz-" + s["quiz_step"]) if mode == "quiz" else ("weak", mode)
    if mode != "quiz" and mode not in WEAK:
        raise ValueError("没有这种练习")
    backup.daily()
    with db.tx():
        old = _load(slot)
        if old and old["queue"] and not fresh and old["mode"].split("-")[0] == mode:
            return view(_use(old))
        if mode == "quiz":
            words, ask = learned_words(), {}
            random.shuffle(words)
        else:
            rows = weak(mode)
            words, ask = [x["word"] for x in rows], {x["word"]: x["ids"] for x in rows}
        words = words[:count]
        if not words:
            raise ValueError("还没有学过的单词，先学一轮新词" if mode == "quiz" else "没有要练的单词")
        if slot == "weak":
            db.run("DELETE FROM sessions WHERE kind='practice'")
        return view(_open(slot, kind, [], words, ask={w: ask[w] for w in words if ask.get(w)}))


def flash():
    """今日速刷：今天学过、复习过的单词，打乱顺序。只看，不记录。"""
    words = phone_today()[:]
    random.shuffle(words)
    return [_flash(w) for w in words[:settings.current()["n_today"]]]


def _flash(w):
    return {"word": w, "fav": bool(state_of(w)["fav"]), "senses": [{"pos": s["pos"], "zh": s["zh"], "uk": s["uk"], "us": s["us"],
                                   "coll": [dict(c, at=library.locate(w, c["en"], s["pos"])[0]) for c in s["coll"][:1]]} for s in library.core_senses(w)]}


def choices():
    """开始页：每种学习有多少个单词、做到哪里。"""
    o, rows = overview(), {k: weak(k) for k in WEAK}
    main, review = _load("main"), _load("review")
    main, review = (x if x and x["queue"] else None for x in (main, review))
    learned, today, open_ = len(learned_words()), len(phone_today()), {}
    for ses in map(_load, ("weak", "practice")):
        if ses and ses["queue"] and ses["mode"].split("-")[0] in WEAK + ("quiz",):
            open_[ses["mode"].split("-")[0]] = {"left": len(ses["review"]) - len(ses["closed"]), "of": len(ses["review"]), "step": ses["mode"].split("-")[-1]}
    bars = _track(dict(main, mode="smart")) if main else _day_bars(o)
    if main and not main["new"]:        # 这一轮只有复习：新词的几条按今天做过的算
        bars = _day_bars(o)[:-1] + bars[-1:]
    if review:
        bars[-1] = _track(review)[0]
    for k, x in rows.items():
        for y in x[:6]:
            y["zh"] = "；".join(s["pos"] + " " + s["zh"] for s in library.core_senses(y["word"]) if not y["ids"] or s["id"] in y["ids"])
    return {"overview": o, "bars": bars, "main": bool(main), "reviewing": bool(review or main and main["part"] == "review"), "open": open_,
            "size": dict({k: len(x) for k, x in rows.items()}, today=today, quiz=learned), "weak": {k: x[:6] for k, x in rows.items()}}


def _day_bars(o):
    """手上没有做到一半的一轮时，几条进度按今天的作答记录算。"""
    day, on = settings.today(), settings.current()["dictation"]
    did, left = o["new_done"] + o["relearned"], o["new_left"]
    bad = dict(db.rows("SELECT step, COUNT(DISTINCT word) FROM log WHERE day=? AND mode IN ('new','relearn') AND ok=0 AND (first=1 OR step='spell') GROUP BY step", (day,)))
    out = []
    for name in ("learn", "dictate", "recall", "check"):
        if name != "dictate" or on:
            out.append({"name": name, "done": round(did / max(did + left, 1), 4), "ok": did, "bad": bad.get("spell" if name == "learn" else name, 0), "of": did + left, "now": False})
    miss = db.value("SELECT COUNT(DISTINCT word) FROM log WHERE day=? AND mode='review' AND ok=0 AND first=1", (day,), default=0)
    return out + [{"name": "review", "done": round(o["reviewed"] / max(o["review_goal"], 1), 4), "ok": o["reviewed"], "bad": miss, "of": o["review_goal"], "now": False}]


def practice(words):
    """“只练这些”：单独一组，不改动排期。"""
    last = {r[0]: r[1] for r in db.rows("SELECT word, MAX(ts) FROM log WHERE mode='practice' GROUP BY word")}
    # 先练没练过的，再练最久没练的，超过一组时才轮得到后面的词
    words = sorted((w for w in dict.fromkeys(words) if w in library.index.words), key=lambda w: last.get(w, 0))[:GROUP]
    if not words:
        raise ValueError("没有可以练习的单词")
    with db.tx():
        return view(_open("practice", "practice", [], words))


# ---------- 会话 ----------

def _load(kind):
    raw = db.value("SELECT data FROM sessions WHERE kind=?", (kind,))
    ses = json.loads(raw) if raw else None
    if ses is None or "phases" not in ses:      # 没有，或是旧版留下的
        return None
    for k, v in (("plan", None), ("extra", False), ("forgot", {}), ("ask", {}), ("used", 0)):       # 旧版留下的一轮没有这几项
        ses.setdefault(k, v)
    old = "batch" not in ses or "round" not in ses
    if "batch" not in ses:
        _upgrade(ses)
    if old:
        _to_rounds(ses)
        _advance(ses)
        _save(ses)          # 错词是打乱的，存下来才每次都一样
    gone = {w for w in ses["new"] + ses["review"] if w not in library.index.words}
    if gone:
        _drop(ses, gone)
    return ses


def _upgrade(ses):
    """旧版留下的没做完的一轮：接着做，新词的辨义挪到默写后面，算出每个环节做完了哪些词。"""
    phases, queue, order = ses["phases"], ses["queue"], list(PHASES[ses["mode"]])
    if _rounds(ses):
        order += ["review:dictate", "review:recall"]
    if ses["mode"] in ("smart", "repeat") and ses["part"] == "new" and queue:
        if "new:recall" in phases or any(i["step"] == "recall" for i in queue):
            phases.insert(sum(p.startswith("new:") for p in phases), "new:check")
            ses["queue"] = queue = [i for i in queue if i["step"] != "check"]
            ses["forgot"] = {}
    ses["phase"] = order[max(0, len(order) - len(phases) - 1)]
    ses.update(batch=None, closed=[], errs={}, keep=None)
    if ses["part"] == "review":
        due = due_words(settings.today())
        ses["keep"] = [w for w in ses["review"] if w in ses.get("unknown", ()) or _spell_due(ses, w, due)]
    left = {i["w"] for i in queue} | set(ses["redo"]) | set(ses["forgot"])
    if ses["part"] == "review" and ses["phase"] != "review:recall":
        left |= set(ses["keep"])
    ses["closed"] = [w for w in ses[ses["part"]] if w not in left]
    for k in ("tally", "stages", "main", "unsure", "unknown", "wrong"):
        ses.pop(k, None)


def _to_rounds(ses):
    """旧版的复习是辨义、听写、默写各一遍。没做完的接着做：考过的不再考，剩下的按轮次来。"""
    ses.update(round=1, slip=[])
    if not _rounds(ses):
        return
    ses["phases"] = [p for p in ses["phases"] if p not in ("review:dictate", "review:recall")]
    if ses["part"] != "review":
        return
    fresh = [i for i in ses["queue"] if not i["redo"]]
    if ses["phase"] == "review:recall":
        ses["round"], ses["slip"] = 2, [w for w in ses["keep"] if w not in ses["closed"] and w not in [i["w"] for i in fresh]]
    elif ses["phase"] == "review:dictate":
        ses["phase"], fresh = "review:check", []
    if fresh != ses["queue"]:
        ses["batch"] = None
    ses["queue"], ses["redo"] = fresh, []
    ses["turn"] += 1        # 页面上还开着的旧题作废
    db.run("DELETE FROM sessions WHERE kind='undo'")


def _use(ses):
    """接着做这一轮：记下时间，“继续学习”回到最近做的那一轮。"""
    ses["used"] = time.time()
    _advance(ses)
    _save(ses)
    return ses


def _save(ses):
    db.run("INSERT OR REPLACE INTO sessions VALUES(?,?)", (ses["slot"], json.dumps(ses, ensure_ascii=False)))


LEARN = ("follow", "spell")        # 每组新词先跟写，再拼写
PHASES = {
    "smart": ["new:learn", "new:dictate", "new:recall", "new:check", "review:check"],       # 复习从第 2 轮起，见 _round
    "new": ["new:learn", "new:dictate", "new:recall", "new:check"],
    "review": ["review:check"],
    "dictate": ["review:dictate", "review:recall"],       # 听写后再默写一遍确认
    "recall": ["review:recall"],
    "check": ["review:check"],
    "quiz-dictate": ["review:dictate"],
    "quiz-recall": ["review:recall"],
    "quiz-check": ["review:check"],
    "practice": ["review:check", "review:recall"],
    # 下面几种是旧版的，留下的没做完的一轮接着做完
    "shuffle": ["review:recall"],
    "free": ["new:follow"],
}
PHASES["repeat"] = PHASES["smart"]


def _open(slot, mode, groups, review, waiting=(), extra=False, ask=None):
    """groups 是分好组的新词，review 是复习的词。
    phase 是现在的环节，phases 是还没开始的环节，queue 是手上这一批剩下的题；
    redo 是这个环节写错、要重新跟写的词，forgot 是想不起来、要再考的意思；
    round 是复习的第几轮，slip 是这一轮默写没写对的词；
    closed 是这个环节已经过关的词，只增不减；batch 是手上这一批的词，以及对的、错的；
    keep 是复习里要接着默写的词；errs 是每个环节错过的词；ask 是辨义常错只考哪几个意思；used 是最近一次开始的时间。"""
    ses = {"id": uuid.uuid4().hex[:12], "slot": slot, "mode": mode, "groups": [list(g) for g in groups],
           "new": [w for g in groups for w in g], "review": list(review), "waiting": list(waiting),
           "phases": list(PHASES["smart" if mode == "new" else mode]), "queue": [], "redo": [], "part": "new", "phase": "",
           "forgot": {}, "missed": [], "peeks": [], "closed": [], "batch": None, "keep": None, "errs": {}, "skipped": [], "answered": 0, "turn": 0, "round": 1, "slip": [],
           "plan": _plan(settings.current()), "extra": extra, "ask": ask or {}, "used": time.time()}
    _advance(ses)
    _save(ses)
    db.run("DELETE FROM sessions WHERE kind='undo'")
    audio.prefetch(ses["new"] + ses["review"], settings.current()["accent"])
    return ses


def _drop(ses, words, refill=False):
    """从这一轮里去掉一些词。refill 是去掉以后补上新词。"""
    for k in ("new", "review", "redo", "closed", "keep", "slip"):
        ses[k] = ses[k] and [w for w in ses[k] if w not in words]
    ses["errs"] = {k: [w for w in v if w not in words] for k, v in ses["errs"].items()}
    if ses["batch"]:
        for k in ("words", "ok", "bad"):
            ses["batch"][k] = [w for w in ses["batch"][k] if w not in words]
    ses["forgot"] = {w: x for w, x in ses["forgot"].items() if w not in words}
    ses["groups"] = [g for g in ([w for w in g if w not in words] for g in ses["groups"]) if g]
    ses["queue"] = [i for i in ses["queue"] if i["w"] not in words]
    if refill:
        _refill(ses)
    _advance(ses)


def _run(words, step, **kw):
    return [{"w": w, "step": step, "redo": False, **kw} for w in words]


def _learn(groups, **kw):
    """每组先跟写，再拼写。"""
    return [i for n, g in enumerate(groups) for step in LEARN for i in _run(g, step, g=n + 1, **kw)]


def _alone(ses):
    """薄弱专练和随机抽查：每个环节单独一条进度，全部单词都做。"""
    return ses["slot"] == "weak" or ses["mode"].startswith("quiz-")


def _rounds(ses):
    """今天的任务：复习一轮一轮地做。"""
    return ses["mode"] in ("smart", "new", "review", "repeat")


def _round(ses):
    """复习第 1 轮是辨义。第 2 轮起先默写上一轮没过的词，再考其中想不起来的意思。都过了返回 False。"""
    if ses["phase"] == "review:recall" and ses["forgot"]:
        ses["phase"] = "review:check"
        ses["queue"] = _run(random.sample(sorted(ses["forgot"]), len(ses["forgot"])), "check", redo=True)
        return True
    words = [w for w in ses["keep"] if w not in ses["closed"]]
    if words:
        ses["round"] += 1
        ses["phase"], ses["slip"] = "review:recall", []
        ses["queue"] = _run(random.sample(words, len(words)), "recall", redo=ses["round"] > 2)      # 第 2 轮是今天第一次默写，要算成绩
    return bool(words)


def _writes(ses):
    return _rounds(ses) or any(p.endswith((":dictate", ":recall")) for p in PHASES[ses["mode"]])


def _hears(ses):
    """听写关掉后，只有专门练听写时才听写。"""
    return settings.current()["dictation"] or ses["mode"] in ("dictate", "quiz-dictate")


def _spell_due(ses, word, due):
    """复习时要不要练拼写：练习都练，平常看拼写到期没有。"""
    if _alone(ses):
        return _writes(ses)
    return ses["slot"] == "practice" or any(c["id"].endswith("#spell") for c in due.get(word, []))


def _phase_words(ses, phase, due):
    part, step = phase.split(":")
    if step == "dictate" and not _hears(ses):
        return []
    if part == "new":
        return ses["new"]
    if step == "check":
        return [w for w in ses["review"] if ses["slot"] in ("practice", "weak") or any(not c["id"].endswith("#spell") for c in due.get(w, []))]
    return ses["keep"] if ses["keep"] is not None else [w for w in ses["review"] if _spell_due(ses, w, due)]


def _advance(ses):
    """手上这一批做完了：先清这个环节的错词，再进入下一个环节。"""
    while not ses["queue"]:
        ses["batch"] = None
        if _rounds(ses) and ses["phase"].startswith("review:"):
            if not _round(ses):
                return
        elif ses["redo"]:
            words = random.sample(ses["redo"], len(ses["redo"]))
            ses["queue"], ses["redo"] = _learn(_groups(words), redo=True), []
        elif ses["forgot"]:
            ses["queue"] = _run(random.sample(sorted(ses["forgot"]), len(ses["forgot"])), "check", redo=True)
        elif ses["phases"] and not _stops(ses):
            phase = ses["phase"] = ses["phases"].pop(0)
            part, step = phase.split(":")
            due = due_today(settings.today())
            if part != ses["part"] or part == "new" or _alone(ses):
                ses["closed"] = []
            ses["part"] = part
            if part == "review" and ses["keep"] is None:
                if ses["mode"] in ("smart", "review"):       # 已经在手机上刷过、又不用写的
                    ses["review"] = [w for w in ses["review"] if w in due]
                ses["keep"] = [w for w in ses["review"] if _spell_due(ses, w, due)]
            words = _phase_words(ses, phase, due)
            if step == "learn":
                ses["queue"] = _learn(ses["groups"])
            else:
                ses["queue"] = _run(words if step == "follow" else random.sample(words, len(words)), step)
        else:
            return
    redo = ses["queue"][0]["redo"]
    if not ses["batch"] or ses["batch"]["redo"] != redo:         # 新的一批，三个数字从头数
        words = dict.fromkeys(i["w"] for i in ses["queue"] if i["redo"] == redo)
        if ses["phase"] == "new:learn" and not redo:             # 新学按全部新词数，改数量后接着数
            words = ses["new"]
        errs = ses["errs"].get(ses["phase"], []) if not redo else []
        ses["batch"] = {"redo": redo, "words": list(words), "ok": [w for w in ses["closed"] if w in words and w not in errs] if not redo else [],
                        "bad": [w for w in errs if w in words]}


def _stops(ses):
    """只学新词：新词做完就停，复习留着。"""
    return ses["mode"] == "new" and ses["phases"][0].startswith("review:")


def _mark(ses, item, clean):
    """这一题做完：记进手上这一批，过关的词闭环。"""
    w, b, phase = item["w"], ses["batch"], ses["phase"]
    if not clean:
        errs = ses["errs"].setdefault(phase, [])
        for x in (errs, b["bad"]):
            if w not in x:
                x.append(w)
        return
    if w in b["bad"] or item["step"] == "follow" and (item["redo"] or phase != "new:follow"):       # 跟写完还要拼写
        return
    if w not in b["ok"]:
        b["ok"].append(w)
    if ses["round"] > 1:        # 默写和辨义在同一轮里都对才过关
        if w not in ses["slip"] and w not in ses["forgot"] and w not in ses["closed"]:
            ses["closed"].append(w)
        return
    wait = phase == "review:dictate" or phase == "review:check" and w in ses["keep"]       # 复习时后面还要写
    if (not wait or _alone(ses)) and w not in ses["redo"] and w not in ses["forgot"] and w not in ses["closed"]:
        ses["closed"].append(w)


def _mode(ses, word):
    """记在作答记录里的类型。"""
    if ses["slot"] == "practice":
        return "practice"
    if ses["slot"] == "weak":       # 到期的内容正好都考到了，才算今天的复习
        due = {c["id"] for c in due_today(settings.today()).get(word, [])}
        return "review" if due and due <= set(ses["ask"].get(word) or [word + "#spell"]) else "weak"
    return "review" if ses["part"] == "review" else "relearn" if word in ses["waiting"] else "new"


def active():
    """最近做的、还没做完的一轮；没有返回 None。"""
    return max((x for x in map(_load, SLOTS) if x and x["queue"]), key=lambda x: x["used"], default=None)


def leave_practice():
    """离开“只练这些”就结束；其余的留着，回来接着做。"""
    ses = _load("practice")
    if ses and ses["mode"] == "practice":
        db.run("DELETE FROM sessions WHERE kind='practice'")


def view(ses):
    """给页面看的当前状态。听写取不到发音时跳过这个词的听写。"""
    if ses is None:
        return None
    s, began = settings.current(), time.monotonic()
    while ses["queue"] and ses["queue"][0]["step"] == "dictate":
        w = ses["queue"][0]["w"]
        sound = audio.fetch if time.monotonic() - began < AUDIO_WAIT else audio.cached
        if _hears(ses) and sound(w, s["accent"]):
            break
        ses["queue"].pop(0)
        ses["batch"]["words"] = [x for x in ses["batch"]["words"] if x != w]
        if (ses["part"] == "new" or _alone(ses)) and w not in ses["closed"]:
            ses["closed"].append(w)
        if _hears(ses) and w not in ses["skipped"]:
            ses["skipped"].append(w)
        _advance(ses)
        _save(ses)
    due = due_today(settings.today()) if ses["phases"] else {}
    rest = len(ses["queue"]) + sum(len(_phase_words(ses, p, due)) * (len(LEARN) if p == "new:learn" else 1) for p in ses["phases"] if p in PHASES[ses["mode"]])
    out = {"id": ses["id"], "mode": ses["mode"], "part": ses["part"], "new": len(ses["new"]), "review": len(ses["review"]), "turn": ses["turn"],
           "round": ses["round"] if _rounds(ses) and ses["part"] == "review" else 0, "item": None, "answered": ses["answered"], "total": ses["answered"] + rest, "skipped": ses["skipped"]}
    if ses["queue"]:
        item = out["item"] = dict(ses["queue"][0])
        item["fav"] = bool(state_of(item["w"])["fav"])
        if item["step"] == "check":
            out["senses"] = _check_senses(ses, item["w"])
        out["drill"] = _drill(ses, item)
        out["peeked"] = [k.split("|")[2] for k in ses["peeks"] if k.startswith(_peek_key(item, ""))]
        out["track"] = _track(ses)
    return out


def _track(ses):
    """页面上的进度条。done 是这个环节已经过关的词占几成，只增不减；
    ok、bad、of 是手上这一批答对几个、答错几个、共几个，重练时 of 是错词数。复习的三步合成一条。"""
    every, out = list(dict.fromkeys(_bar(ses, p) for p in PHASES[ses["mode"]])), []
    now, alone = _bar(ses, ses["phase"]), _alone(ses)
    for n, name in enumerate(every):
        part = "review" if name == "review" or alone else "new"
        size, at = len(ses[part]), n - every.index(now)
        if name == "dictate" and at and not _hears(ses):
            continue
        if at == 0:
            b = ses["batch"]
            row = {"done": round(len(ses["closed"]) / max(size, 1), 4), "ok": len(b["ok"]), "bad": len(b["bad"]), "of": len(b["words"])}
        elif at < 0:
            row = {"done": 1, "ok": size, "bad": len(ses["errs"].get(part + ":" + name, [])), "of": size}
        else:
            row = {"done": 0, "ok": 0, "bad": 0, "of": size}
        out.append(dict(row, name=name, now=at == 0))
    return out


def _bar(ses, phase):
    part, step = phase.split(":")
    return part if part == "review" and not _alone(ses) else step


def _same(queue):
    """从头数起，连续有几题是同一步、同一组。"""
    key = lambda i: (i["step"], i.get("g"))
    return next((n for n, i in enumerate(queue) if key(i) != key(queue[0])), len(queue))


def _drill(ses, item):
    """每个词义这次用第几条搭配：新词的听写前、默写、辨义各用一条，以后每复习一次换一条。"""
    reps = {r["id"]: r["reps"] for r in db.rows("SELECT id, reps FROM cards WHERE word=?", (item["w"],))}
    ahead = {"new:recall": 1, "new:check": 2}.get(ses["phase"], 0) if ses["slot"] != "practice" else int(item["redo"])
    if ses["phase"] == "review:check":
        ahead += ses["round"] - 1       # 刚默写过这一条，重考换一条
    return {s["id"]: library.drill(s, (reps.get(s["id"]) or 0) + ahead) for s in library.core_senses(item["w"])}


def _check_senses(ses, word):
    """新词和练习考全部常考词义；复习只考到期的词义；重考只考刚才想不起来的。"""
    ids = [s["id"] for s in library.core_senses(word)]
    if ses["queue"][0]["redo"]:
        return [i for i in ids if i in ses["forgot"].get(word, [])] or ids
    if ses["part"] == "new":
        return ids
    if ses["slot"] == "weak":
        return [i for i in ids if i in ses["ask"].get(word, [])] or ids
    if ses["slot"] != "practice":
        due = {c["id"] for c in due_words(settings.today()).get(word, [])}
        ids = [i for i in ids if i in due] or ids
    return ids


# ---------- 作答 ----------

class Stale(ValueError):
    """页面上的题已经不是当前这一题（例如开了两个窗口）。"""


def _current(session_id, turn):
    ses = next((x for x in map(_load, SLOTS) if x and x["id"] == session_id), None)
    if not ses or not ses["queue"] or ses["turn"] != turn:
        raise Stale("这一题已经在别处答过了")
    return ses


def _plain(text):
    """比较时不看大小写、重音符号、连字符和标点：café 写成 cafe、by-pass 写成 bypass 都算对。"""
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if c.isalnum())


def judge(word, typed):
    """标出错在哪几个字母，再指出错在前缀、词根还是后缀。"""
    w, typed = library.get(word), str(typed).strip().lower()
    ok = _plain(typed) == _plain(word)
    letters = [{"c": c, "ok": True, "got": c} for c in word] if ok else _letters(word, typed)
    parts, at = [], 0
    for i, p in enumerate(w["parts"]):
        mine = letters[at:at + len(p["form"])]
        at += len(p["form"])
        part, got, right = library.index.parts[p["part"]], "".join(x["got"] for x in mine), all(x["ok"] for x in mine)
        hint = ""
        if not right and got in [v.strip("-") for v in [part["main"]] + part["variants"]]:
            after, name = "".join(q["form"] for q in w["parts"][i + 1:]), part["main"]
            if part["kind"] == "prefix" and after and p["form"] != name.strip("-"):
                hint = "%s 在 %s 前写成 %s-" % (name, after[0], p["form"])
            else:
                hint = "这里写成 %s" % p["form"]
        parts.append({"part": p["part"], "kind": part["kind"], "form": p["form"], "input": got, "ok": right, "hint": hint})
    return {"ok": ok, "typed": typed, "letters": [{"c": x["c"], "ok": x["ok"]} for x in letters], "parts": parts}


def wrong_letters(word, typed):
    """写错的字母：[第几个字符, 应写什么, 写成什么]，漏写的是空的。"""
    typed = str(typed).strip().lower()
    return [] if _plain(typed) == _plain(word) else [[i, x["c"], x["got"]] for i, x in enumerate(_letters(word, typed)) if not x["ok"]]


def _letters(text, typed):
    """用最少改动对齐，标出单词里没写对的字母；got 是对应位置写的字母。连字符等不用写，不算错。"""
    at = [i for i, c in enumerate(text) if c.isalnum()]
    whole = [{"c": c, "ok": True, "got": ""} for c in text]
    marks = _align([text[i] for i in at], [c for c in typed if c.isalnum()])
    for i, x in zip(at, marks):
        whole[i] = x
    return whole


def _align(word, typed):
    n, m = len(word), len(typed)
    a, b = [_plain(c) for c in word], [_plain(c) for c in typed]
    cost = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n, -1, -1):
        for j in range(m, -1, -1):
            if i == n or j == m:
                cost[i][j] = (n - i) + (m - j)
            else:
                cost[i][j] = min(cost[i + 1][j + 1] + (a[i] != b[j]), cost[i + 1][j] + 1, cost[i][j + 1] + 1)
    out, i, j = [], 0, 0
    extra = ""          # 开头多写的字母，算在第一个字母上
    while i < n:
        if j < m and cost[i][j] == cost[i + 1][j + 1] + (a[i] != b[j]):
            out.append({"c": word[i], "ok": a[i] == b[j] and not extra, "got": extra + typed[j]})
            i, j, extra = i + 1, j + 1, ""
        elif cost[i][j] == cost[i + 1][j] + 1:
            out.append({"c": word[i], "ok": False, "got": extra})
            i, extra = i + 1, ""
        else:
            if out:
                out[-1].update(ok=False, got=out[-1]["got"] + typed[j])
            else:
                extra += typed[j]
            j += 1
    if out and j < m:
        out[-1].update(ok=False, got=out[-1]["got"] + "".join(typed[j:]))
    return out


def _log(day, ses, item, ok, card=None, answer="", ms=0, slip=0):
    practice_only = item["redo"] or item["step"] == "spell"     # 照着学的，不算第一次作答
    cur = db.run("INSERT INTO log(ts,day,word,mode,step,card,ok,first,slip,answer,ms) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                 (config.now().timestamp(), day, item["w"], _mode(ses, item["w"]), item["step"], card, int(ok),
                  int(not practice_only), slip, answer, min(max(int(ms), 0), MAX_MS)))
    return cur.lastrowid


def grade(card_id, word, rating, day, fresh=False):
    """更新一张卡的排期。同一天只算第一次作答。fresh 是挪回重学的词，从头算起。"""
    r = db.one("SELECT * FROM cards WHERE id=?", (card_id,))
    if r is not None and r["last"] == day:
        return
    reps, lapses = (r["reps"], r["lapses"] + (rating == fsrs.AGAIN)) if r is not None else (0, 0)
    if fresh or r is None or r["s"] is None:
        s, d = fsrs.first(rating)
    else:
        s, d = fsrs.update(r["s"], r["d"], day - r["last"], rating)
    ivl = fsrs.interval(s, settings.current()["retention"])
    kind = "spell" if card_id.endswith("#spell") else "sense"
    db.run("INSERT OR REPLACE INTO cards VALUES(?,?,?,?,?,?,?,?,?,?)",
           (card_id, word, kind, s, d, day + ivl, day, ivl, reps + 1, lapses))


def _misses(word, misses):
    """作答中写错过的字母。页面给的是 [第几个字母, 写成什么]。"""
    at, out = [i for i, c in enumerate(word) if c.isalnum()], []
    for i, got in list(misses or [])[:50]:
        if isinstance(i, int) and 0 <= i < len(at) and isinstance(got, str) and len(got) == 1 and _plain(got) != _plain(word[at[i]]):
            out.append([at[i], word[at[i]], got.lower()])
    return out


def answer_typed(session_id, turn, typed, ms=0, misses=()):
    """跟写、拼写、听写、默写。看过提示的听写和默写，写对了也算错；拼写和听写写错字母时有提示，改对了也算错。"""
    with db.tx():
        ses = _current(session_id, turn)
        item = ses["queue"][0]
        if item["step"] == "check":
            raise Stale("这一题是考意思")
        result = judge(item["w"], typed)
        if item["step"] == "follow" and not result["ok"]:
            return {"result": result, "session": view(ses), "stay": True}   # 跟写照着改对为止
        result["peeked"] = _peeked(ses, item)
        before = _misses(item["w"], misses) if item["step"] != "recall" else []
        left = wrong_letters(item["w"], typed) if result["typed"] else []
        for x in left:          # 写错后没改的，只算一次
            same = [i for i, y in enumerate(before) if y[0] == x[0]]
            if same:
                before.pop(same[-1])
        result["misses"] = before + left
        for x in before:
            result["letters"][x[0]]["ok"] = False
        _snapshot(ses, item)
        track = _apply_typed(ses, item, result, ms)
        return {"result": result, "session": view(ses), "track": track}


def _peek_key(item, sense):
    """重考时重新算，前面看过提示不影响。"""
    return "%s|%s|%s" % (item["w"], item["step"] + "*" * item["redo"], sense)


def _peeked(ses, item, sense=""):
    return _peek_key(item, sense) in ses["peeks"]


def peek(session_id, turn, sense=""):
    """作答前看了提示。记在这一轮里，跳过再回来也算看过。"""
    with db.tx():
        ses = _current(session_id, turn)
        item = ses["queue"][0]
        if item["step"] in ("dictate", "recall", "check") and not _peeked(ses, item, sense):
            ses["peeks"].append(_peek_key(item, sense))
            _save(ses)
        return {}


def _apply_typed(ses, item, result, ms, slip=0):
    day, w, step = settings.today(), item["w"], item["step"]
    letters = result.get("misses", [])
    clean = result["ok"] and not result.get("peeked") and not letters
    ok = clean or step == "follow"          # 跟写是照着改对为止，写错过只记进错词
    ses["queue"].pop(0)
    ses["answered"] += 1
    ses["turn"] += 1
    log_id = _log(day, ses, item, ok, answer=result["typed"][:200], ms=ms, slip=slip)
    for x in letters:
        db.run("INSERT INTO letter_log VALUES(?,?,?,?)", (log_id, *x))
    if step in ("dictate", "recall"):
        for p in result["parts"]:
            if p["input"]:
                db.run("INSERT INTO part_log VALUES(?,?,?,?,?)", (log_id, p["part"], p["form"], p["input"], int(p["ok"])))
        if step == "dictate" and not ok:
            ses["missed"].append(w)
        if step == "recall" and not item["redo"]:
            _after_recall(ses, w, ok, day)
    if not clean and ses["round"] > 1:
        ses["slip"].append(w)
    elif not clean and w not in ses["redo"]:
        ses["redo"].append(w)
    if item["redo"]:        # 下一轮再默写时重新算
        ses["peeks"] = [k for k in ses["peeks"] if not k.startswith(_peek_key(item, ""))]
    _mark(ses, item, clean)
    track = _track(ses)          # 刚答完、还没换到下一批时的进度，看结果时显示
    _advance(ses)
    _save(ses)
    return track


def _after_recall(ses, w, ok, day):
    """默写第一次就错算忘了；听写错、默写对算较难；都对算记得。"""
    mode, spell = _mode(ses, w), w + "#spell"
    rating = fsrs.AGAIN if not ok else fsrs.HARD if w in ses["missed"] else fsrs.GOOD
    if mode in ("new", "relearn"):
        # 第一次默写就算学过，排好拼写；意思等辨义时再排，先占个位置，明天到期
        fresh = mode == "relearn"
        grade(spell, w, rating, day, fresh)
        for s in library.core_senses(w):
            db.run("""INSERT INTO cards VALUES(?,?,'sense',NULL,?,?,NULL,0,0,0)
                      ON CONFLICT(id) DO UPDATE SET s=NULL, d=excluded.d, due=excluded.due, last=NULL, ivl=0""",
                   (s["id"], w, fsrs.first(fsrs.GOOD)[1], day + 1))
        _set_state(w, status="learning", **({"relearn": None} if fresh else {"learned": day}))
    elif ses["slot"] == "weak" or mode == "review" and (not ok or spell in {c["id"] for c in due_words(day).get(w, [])}):
        grade(spell, w, rating, day)


def answer_check(session_id, turn, results, ms=0):
    """看搭配想词性和意思：每个词义选记得或不记得。看过提示的算不记得。
    第一次的结果用来排期；有想不起来的，新词先重练、复习先默写，再考这些意思，直到记得。"""
    with db.tx():
        ses = _current(session_id, turn)
        item = ses["queue"][0]
        if item["step"] != "check":
            raise Stale("这一题不是考意思")
        w, day = item["w"], settings.today()
        ids = _check_senses(ses, w)
        if set(results) != set(ids) or not all(isinstance(v, bool) for v in results.values()):
            raise ValueError("每个词义都要选记得或不记得")
        db.run("DELETE FROM sessions WHERE kind='undo'")
        results = {i: v and not _peeked(ses, item, i) for i, v in results.items()}
        ses["queue"].pop(0)
        ses["answered"] += 1
        ses["turn"] += 1
        for i, sid in enumerate(ids):
            _log(day, ses, item, results[sid], card=sid, ms=ms if i == 0 else 0)
            if ses["slot"] != "practice" and not item["redo"]:
                grade(sid, w, fsrs.GOOD if results[sid] else fsrs.AGAIN, day)
        for key in [k for k in ses["peeks"] if item["redo"] and k.startswith(_peek_key(item, ""))]:
            ses["peeks"].remove(key)
        bad = [i for i in ids if not results[i]]
        if w not in ses["slip"]:        # 意思想起来了、默写又错了的，下一轮两样都再来
            ses["forgot"].pop(w, None)
        if bad:
            ses["forgot"][w] = bad
            if not item["redo"]:
                if not (_rounds(ses) and ses["part"] == "review"):
                    ses["redo"].append(w)
                if ses["keep"] is not None and w not in ses["keep"] and _writes(ses):
                    ses["keep"].append(w)
        _mark(ses, item, not bad)
        track = _track(ses)
        _advance(ses)
        _save(ses)
        return {"session": view(ses), "track": track}


def phone_due():
    """手机上“到期复习”的内容：今天这一份复习里到期的意思，(单词, 词义编号)。拼写不在手机上考。"""
    s, day = settings.current(), settings.today()
    due, words = due_today(day), []
    left = len(due) if not s["review_cap"] else max(0, s["review_cap"] - len(reviewed_words(day, due)))
    for slot in ("main", "review"):         # 电脑上已经安排进这一轮的先刷
        ses = _load(slot)
        words += [w for w in ses["review"] if w in due] if ses and ses["queue"] else []
    words = list(dict.fromkeys(words + _oldest(due, day)[:left]))
    return [(w, s["id"]) for w in words for ids in [{c["id"] for c in due[w]}] for s in library.core_senses(w) if s["id"] in ids]


def phone_answer(card_id, ok, ms=0):
    """手机上刷到期的意思。只有今天到期、还没考过的才记；电脑上没做完的一轮跟着变。"""
    if not isinstance(ok, bool):
        raise ValueError("要选记得或不记得")
    with db.tx():
        day, w = settings.today(), str(card_id).rsplit("#", 1)[0]
        _need(w)
        if card_id == w + "#spell" or card_id not in [c["id"] for c in due_words(day).get(w, [])]:
            return {"counted": False}
        db.run("INSERT INTO log(ts,day,word,mode,step,card,ok,first,slip,answer,ms) VALUES(?,?,?,'phone','check',?,?,1,0,'',?)",
               (config.now().timestamp(), day, w, card_id, int(ok), min(max(int(ms), 0), MAX_MS)))
        grade(card_id, w, fsrs.GOOD if ok else fsrs.AGAIN, day)
        for slot in ("main", "review"):
            ses = _load(slot)
            if ses and ses["queue"] and w in ses["review"]:
                _follow_phone(ses, w, day)
        return {"counted": True}


def _follow_phone(ses, w, day):
    """电脑上正在进行的一轮：手机上考过的意思不再考，不记得的加进默写。"""
    if "review:check" in ses["phases"]:
        if w not in due_today(day):
            _drop(ses, {w})
            _save(ses)
        return
    item = next((i for i in ses["queue"] if i["w"] == w and i["step"] == "check" and not i["redo"]), None)
    if ses["phase"] != "review:check" or not item:
        return
    good = phoned(day)[w]
    if not good and w not in ses["keep"]:
        ses["keep"].append(w)
    if ses["queue"][0] is item:
        ses["turn"] += 1            # 电脑上正显示着这一题，作废重取
    if all(c["id"].endswith("#spell") for c in due_words(day).get(w, [])):
        ses["queue"].remove(item)
        _mark(ses, item, good)
        _advance(ses)
    _save(ses)


def phone_preview():
    """今天要学、还没开始学的新词。电脑上还没开始，就按同样的规则先选好，不存。"""
    s, day = settings.current(), settings.today()
    done, main = used_up(day), _load("main")
    if main and main["queue"] and main["new"]:
        return [w for w in main["new"] if w not in done]
    return _new_words(s, day, max(0, s["new_per_day"] - len(done)))[0]


def phone_today():
    """今天学过、复习过的单词，先学的在前。"""
    return [r[0] for r in db.rows("""SELECT word FROM log WHERE day=? AND (mode IN ('review','phone','weak') OR mode IN ('new','relearn') AND step='recall')
                                     GROUP BY word ORDER BY MIN(id)""", (settings.today(),)) if r[0] in library.index.words]


def _snapshot(ses, item):
    """记下作答之前的样子，供“手误”撤回。"""
    w = item["w"]
    st = db.one("SELECT * FROM state WHERE word=?", (w,))
    data = {"slot": "undo", "session": json.loads(json.dumps(ses)), "word": w,
            "state": dict(st) if st else None, "log": db.value("SELECT MAX(id) FROM log", default=0),
            "cards": [dict(r) for r in db.rows("SELECT * FROM cards WHERE word=?", (w,))]}
    _save(data)


def slip(session_id, turn):
    """刚才写错是手误：撤回那次记录，按写对处理。"""
    with db.tx() as con:
        raw = db.value("SELECT data FROM sessions WHERE kind='undo'")
        undo = json.loads(raw) if raw else None
        if not undo or undo["session"]["id"] != session_id or undo["session"]["turn"] + 1 != turn or "round" not in undo["session"]:
            raise Stale("只能更正刚才那一题")
        w = undo["word"]
        last = db.one("SELECT * FROM log WHERE id > ? ORDER BY id LIMIT 1", (undo["log"],))
        if last is None or last["ok"]:
            raise Stale("刚才那一题没有写错")
        if not last["answer"] or _peeked(undo["session"], undo["session"]["queue"][0]):
            raise Stale("想不起来或看过提示的，不能算打错")
        con.execute("DELETE FROM part_log WHERE log_id > ?", (undo["log"],))
        con.execute("DELETE FROM letter_log WHERE log_id > ?", (undo["log"],))
        con.execute("DELETE FROM log WHERE id > ?", (undo["log"],))
        con.execute("DELETE FROM cards WHERE word=?", (w,))
        for c in undo["cards"]:
            con.execute("INSERT INTO cards(%s) VALUES(%s)" % (",".join(c), ",".join("?" * len(c))), tuple(c.values()))
        con.execute("DELETE FROM state WHERE word=?", (w,))
        if undo["state"]:
            c = undo["state"]
            con.execute("INSERT INTO state(%s) VALUES(%s)" % (",".join(c), ",".join("?" * len(c))), tuple(c.values()))
        ses = undo["session"]
        item = ses["queue"][0]
        _apply_typed(ses, item, judge(w, w), last["ms"], slip=1)
        con.execute("DELETE FROM sessions WHERE kind='undo'")
        return {"session": view(ses)}


def later(session_id, turn):
    """还没作答就跳过：放到这一步（这一组）的末尾，不记对错。"""
    with db.tx():
        ses = _current(session_id, turn)
        n = _same(ses["queue"])
        ses["queue"].insert(n - 1, ses["queue"].pop(0))
        ses["turn"] += 1
        _save(ses)
        db.run("DELETE FROM sessions WHERE kind='undo'")
        return {"session": view(ses)}


# ---------- 标记 ----------

def favorite(word, on):
    _need(word)
    _set_state(word, fav=int(bool(on)))


def _need(word):
    if word not in library.index.words:
        raise ValueError("词库里没有这个单词")


def mark_known(words, by="manual"):
    """标为已掌握，可以一次标多个。新学时标的马上补上新词；以后标的不补，算用掉今天的名额。"""
    words = {words} if isinstance(words, str) else set(words)
    with db.tx():
        before = {k: db.value("SELECT data FROM sessions WHERE kind=?", (k,)) for k in SLOTS}
        old = {w: db.one("SELECT * FROM state WHERE word=?", (w,)) for w in words}
        for w in words:
            _need(w)
            _set_state(w, status="known", known_by=by, relearn=None, screened=1)
        passed = db.value("SELECT data FROM sessions WHERE kind='passed'")
        for slot in SLOTS:
            ses = _load(slot)
            if ses and ses["queue"] and words & set(ses["new"] + ses["review"]):
                if slot == "main" and ses["part"] == "new" and "new:dictate" not in ses["phases"]:
                    _set_passed(settings.today(), _passed(settings.today()) | words & set(ses["new"]))
                _drop(ses, words, refill=slot == "main" and bool(words & set(ses["new"])))
                ses["turn"] += 1
                _save(ses)
                audio.prefetch(ses["new"] + ses["review"], settings.current()["accent"])
        db.run("DELETE FROM sessions WHERE kind='undo'")
        after = {k: db.value("SELECT data FROM sessions WHERE kind=?", (k,)) for k in SLOTS}
        _save({"slot": "known", "state": {w: dict(r) if r else None for w, r in old.items()}, "sessions": {k: [before[k], after[k]] for k in SLOTS if before[k] != after[k]}, "passed": passed})


def undo_known(words):
    """撤销刚才的“已掌握”。这期间没有接着作答，手上的一轮就回到原来那一题。"""
    with db.tx() as con:
        raw = db.value("SELECT data FROM sessions WHERE kind='known'")
        undo = json.loads(raw) if raw else None
        if not undo or set(undo["state"]) != set(words):
            raise Stale("只能撤销刚才标的")
        for w, r in undo["state"].items():
            con.execute("DELETE FROM state WHERE word=?", (w,))
            if r:
                con.execute("INSERT INTO state(%s) VALUES(%s)" % (",".join(r), ",".join("?" * len(r))), tuple(r.values()))
        for kind, (before, after) in undo["sessions"].items():
            if db.value("SELECT data FROM sessions WHERE kind=?", (kind,)) == after:
                ses = json.loads(before)
                ses["turn"] = json.loads(after)["turn"] + 1
                _save(ses)
        con.execute("DELETE FROM sessions WHERE kind IN ('known','passed')")
        if undo.get("passed"):
            con.execute("INSERT INTO sessions VALUES('passed',?)", (undo["passed"],))


def unmark_known(word):
    """加回来。学过的词接着原来的排期，没学过的回到未学。"""
    with db.tx():
        _need(word)
        learned = db.one("SELECT 1 FROM cards WHERE word=?", (word,))
        _set_state(word, status="learning" if learned else "new", known_by=None)


# ---------- 筛词 ----------

def screen_page(size=50):
    """按词频从高到低，每屏 50 个还没筛过的词。"""
    done = {r[0] for r in db.rows("SELECT word FROM state WHERE screened=1 OR status != 'new'")}
    left = [w for w in library.index.order if w not in done]
    left.sort(key=lambda w: -library.index.words[w]["freq"])
    known = [r[0] for r in db.rows("SELECT word FROM state WHERE status='known' AND known_by='screen' ORDER BY word")]
    return {"words": left[:size], "left": len(left), "total": len(library.index.words),
            "known": [{"word": w, "zh": library.get(w)["senses"][0]["zh"]} for w in known if w in library.index.words]}


def screen_save(known, unknown):
    with db.tx():
        for w in list(known) + list(unknown):
            _need(w)
        mark_known([w for w in known if state_of(w)["status"] == "new"], "screen")
        for w in unknown:
            _set_state(w, screened=1)
    count = min(5, len(known), max(1, round(len(known) * 0.1))) if known else 0
    return [_question(w) for w in random.sample(list(known), count)]


def screen_undo(words):
    """撤销刚筛的一屏：没学过的词都回到没筛过的样子。"""
    with db.tx():
        for w in words:
            _need(w)
            if not db.one("SELECT 1 FROM cards WHERE word=?", (w,)):
                _set_state(w, status="new", known_by=None, screened=0)


def _question(word):
    """从认识的词里抽查：选出词义。"""
    right = library.core_senses(word)[0]
    own = {s["zh"] for s in library.get(word)["senses"]}
    pool = {s["zh"] for w in library.index.words.values() if w["word"] != word
            for s in w["senses"] if s["core"] and s["pos"] == right["pos"] and s["zh"] not in own}
    if len(pool) < 3:
        pool |= {s["zh"] for w in library.index.words.values() for s in w["senses"] if s["core"] and s["zh"] not in own}
    choices = random.sample(sorted(pool), min(3, len(pool))) + [right["zh"]]
    random.shuffle(choices)
    return {"word": word, "pos": right["pos"], "choices": choices}


def screen_answer(word, choice):
    """选错的放回待学。"""
    _need(word)
    ok = choice in {s["zh"] for s in library.core_senses(word)}
    if not ok and state_of(word)["status"] == "known":
        unmark_known(word)
    return {"ok": ok, "right": library.core_senses(word)[0]["zh"]}
