"""词库：从 words/*.json 导入数据库，并在内存里建好索引，供学习页拨动部件和总表使用。"""
import hashlib
import json
import re
import unicodedata
from collections import defaultdict

from . import config, db

KIND_NAME = {"prefix": "前缀", "root": "词根", "base": "基词", "suffix": "后缀"}
KIND_TAG = {"prefix": "前", "suffix": "后", "root": "根", "base": "基词"}      # 数量标签上的简写，按这个顺序排
MAX_CORE = 5          # 每个词性至少有一个词义要考，down 有 5 个词性


class BadLibrary(ValueError):
    pass


class Index:
    def __init__(self):
        self.words = {}                       # word -> 词条
        self.parts = {}                       # id -> 部件
        self.order = []                       # 单词，按词库顺序
        self.base_ids = defaultdict(list)     # 基词 -> 部件 id
        self.by_part = defaultdict(list)      # 部件 id -> 单词
        self.sig = {}                         # word -> 部件 id 的元组
        self.by_sig = defaultdict(list)       # 部件 id 的元组 -> 单词
        self.holes = defaultdict(list)        # （前面的部件，空位类型，后面的部件）-> [(部件, 单词)]
        self.homo = defaultdict(list)         # 单词 -> [(写法相同的部件 id, 说明)]
        self.up = {}                          # 派生词 -> 上一级的词
        self.down = defaultdict(list)         # 词 -> 由它直接派生的词，含词库外的
        self.ext = {}                         # 词库外的派生词 -> {w, pos, zh}
        self.texts = set()                    # 允许取发音的文本
        self.line = []                        # 单词，按翻看顺序：先换后面的部件，再换前面的
        self.echo = {}                        # 口音 -> {音标: 读这个音的单词}，用到时才建
        self.spot = {}                        # word -> (在 line 里的位置, 组内第几个, 组内个数)


index = Index()


def _files():
    return sorted(config.WORDS.glob("*.json"))


def _check(parts, words, where):
    for w in words:
        name = w["word"]
        if w["kind"] not in ("split", "whole"):
            raise BadLibrary("%s：%s 的类型不对" % (where, name))
        for p in w["parts"]:
            if p["part"] not in parts:
                raise BadLibrary("%s：%s 用到了没有定义的部件 %s" % (where, name, p["part"]))
            q = parts[p["part"]]
            if q["kind"] == "base" and len(q.get("pos", [])) != len(q["meanings"]):
                raise BadLibrary("%s：基词 %s 的每个意思都要有词性" % (where, q["main"]))
        if w["parts"] and "".join(p["form"] for p in w["parts"]) != name:
            raise BadLibrary("%s：%s 的部件拼起来不等于单词" % (where, name))
        if w["kind"] == "split" and not w["parts"]:
            raise BadLibrary("%s：%s 标为可拆，但没有部件" % (where, name))
        core = [s for s in w["senses"] if s["core"]]
        if not 1 <= len(core) <= MAX_CORE:
            raise BadLibrary("%s：%s 的常考词义应为 1 到 %d 个" % (where, name, MAX_CORE))
        ids = [s["id"] for s in w["senses"]]
        if len(set(ids)) != len(ids) or any(not i.startswith(name + "#") for i in ids):
            raise BadLibrary("%s：%s 的词义编号重复或写错" % (where, name))
        if any(i not in ids for i in w.get("at", {}).values()):
            raise BadLibrary("%s：%s 的派生词指向了不存在的词义" % (where, name))
        _check_memo(w, where)
        a = w.get("also")          # 也是哪个动词的变化形式，只给看，不考
        if a and not (all(a.get(k) for k in ("w", "pos", "zh", "form")) and re.search(r"\b%s\b" % re.escape(name), a["coll"]["en"], re.I)):
            raise BadLibrary("%s：%s 的“也是”没写全，或搭配里没有这个单词" % (where, name))


def _check_memo(w, where):
    """词根助记 memo 讲部件怎么变成意思，串记 chain 把几个意思串起来，各是一句话。
    [n1|合同] 标出讲的是哪个意思，(tract) 标出部件。两句合起来，每个词性都要讲到；
    同一个说法有两个词性时（拥抱，动词和名词），讲过一次就算。"""
    name, pos, told, both = w["word"], {s["id"]: s["pos"] for s in w["senses"]}, set(), ""
    for key, label, forms in (("memo", "词根助记", [p["form"] for p in w.get("parts", [])]), ("chain", "串记", [])):
        text = w.get(key)
        if not text:
            continue
        marks = re.findall(r"\[(\w+)\|[^\[\]|]+\]", text)
        said = {name + "#" + i for i in marks}
        plain = re.sub(r"\([^()]*\)|\[\w+\||\]", "", text)
        if not said or said - set(pos) or len(marks) != text.count("[") or re.search(r"[\[\]|()]", plain):
            raise BadLibrary("%s：%s 的%s标错了意思" % (where, name, label))
        if sorted(re.findall(r"\(([^()]*)\)", text)) != sorted(forms) or (key == "memo" and not forms):
            raise BadLibrary("%s：%s 的%s里的部件和拆分不一致" % (where, name, label))
        if len(plain) > 40:
            raise BadLibrary("%s：%s 的%s太长" % (where, name, label))
        told |= {pos[i] for i in said}
        both += plain + "。"
    told |= {s["pos"] for s in w["senses"] if told and any(x and x in both for x in re.split("[；，、]", re.sub("（[^（）]*）", "", s["zh"])))}
    if told and {s["pos"] for s in w["senses"] if s["core"]} - told:
        raise BadLibrary("%s：%s 的助记漏了词性" % (where, name))


def load():
    """词库文件有变化才重新导入。只重建词库表，不动学习记录。"""
    blobs = [(f.name, f.read_bytes()) for f in _files()]
    digest = hashlib.sha256(b"\0".join(n.encode() + b"\0" + b for n, b in blobs)).hexdigest()
    if db.value("SELECT value FROM meta WHERE key='lib'") != digest:
        _import(blobs, digest)
    _build()
    return len(index.words)


def _import(blobs, digest):
    files = sorted((dict(json.loads(b), _name=n) for n, b in blobs), key=lambda f: (f.get("order", 0), f["_name"]))
    parts, words, seen = {}, [], set()
    for f in files:
        for p in f["parts"]:
            parts.setdefault(p["id"], p)
    for f in files:
        _check(parts, f["words"], f["_name"])
        for w in f["words"]:
            if w["word"] not in seen:
                seen.add(w["word"])
                words.append(w)
    for w in words:
        if w.get("also") and w["also"]["w"] not in seen:
            raise BadLibrary("%s 的“也是”指向了词库里没有的 %s" % (w["word"], w["also"]["w"]))
    with db.tx() as con:
        con.execute("DELETE FROM words")
        con.execute("DELETE FROM parts")
        con.executemany("INSERT INTO parts VALUES(?,?,?,?,?)",
                        [(p["id"], p["kind"], p["main"], i, json.dumps(p, ensure_ascii=False))
                         for i, p in enumerate(parts.values())])
        con.executemany("INSERT INTO words VALUES(?,?,?,?,?,?)",
                        [(w["word"], w["kind"], w["freq"], w["topic"], i, json.dumps(w, ensure_ascii=False))
                         for i, w in enumerate(words)])
        # 已经在学的词如果多出了新的常考词义，补一张今天到期的卡
        learning = {r[0] for r in con.execute("SELECT word FROM state WHERE status='learning'")}
        have = {r[0] for r in con.execute("SELECT id FROM cards")}
        from . import settings
        day = settings.today()
        for w in words:
            if w["word"] in learning:
                for s in w["senses"]:
                    if s["core"] and s["id"] not in have:
                        con.execute("INSERT INTO cards VALUES(?,?,?,?,?,?,?,?,?,?)",
                                    (s["id"], w["word"], "sense", None, None, day, None, 0, 0, 0))
        con.execute("INSERT OR REPLACE INTO meta VALUES('lib', ?)", (digest,))


def _build():
    global index
    ix = Index()
    for r in db.rows("SELECT data FROM parts ORDER BY seq"):
        p = json.loads(r["data"])
        ix.parts[p["id"]] = p
        for h in p.get("homo", []):
            ix.homo[h["form"]].append((p["id"], h))
        if p["kind"] == "base":
            ix.base_ids[p["main"]].append(p["id"])
    for r in db.rows("SELECT data FROM words ORDER BY seq"):
        w = json.loads(r["data"])
        name = w["word"]
        ix.words[name] = w
        ix.order.append(name)
        sig = tuple(p["part"] for p in w["parts"])
        ix.sig[name] = sig
        if sig:
            ix.by_sig[sig].append(name)
        for i, pid in enumerate(sig):
            if name not in ix.by_part[pid]:
                ix.by_part[pid].append(name)
            ix.holes[(sig[:i], ix.parts[pid]["kind"], sig[i + 1:])].append((pid, name))
        ix.texts.add(name)
        for s in w["senses"]:
            ix.texts.update(c["en"] for c in s["coll"])
    for name in ix.order:
        w = ix.words[name]
        ix.up[name] = [p for p in w.get("up", []) if p in ix.words]
        for p in ix.up[name]:
            ix.down[p].append(name)
        for d in w.get("ext", []):
            if d["w"] not in ix.words:
                ix.ext[d["w"]] = d
                ix.down[name].append(d["w"])
    _line(ix)
    index = ix


def _line(ix):
    """排出翻看顺序。前面的部件先不动，从最后一个部件换起；后面的换完了，再换前一个。整词排在最后，按主题分组。"""
    first, keys = {}, {}
    core = lambda pid: ix.parts[pid]["kind"] in ("root", "base")
    for n, name in enumerate(ix.order):
        sig = ix.sig[name]
        for i in range(len(sig)):
            first.setdefault(sig[:i + 1], n)
        first.setdefault(ix.words[name]["topic"], n)
    for n, name in enumerate(ix.order):
        sig, path, seen = ix.sig[name], [], False
        for i, pid in enumerate(sig):
            kind = "core" if core(pid) else ix.parts[pid]["kind"]
            turn = ("suffix", "core", "prefix") if seen else ("prefix", "core", "suffix") if i == 0 else ("core", "prefix", "suffix")
            path.append((turn.index(kind), first[sig[:i + 1]]))
            seen = seen or kind == "core"
        keys[name] = (0, path, n) if sig else (1, [(0, first[ix.words[name]["topic"]])], n)
    ix.line = sorted(ix.order, key=keys.get)
    groups = defaultdict(list)
    for name in ix.line:
        groups[_stem(ix, name)].append(name)
    at = {name: i for i, name in enumerate(ix.line)}
    for ws in groups.values():
        for i, name in enumerate(ws):
            ix.spot[name] = (at[name], i + 1, len(ws))


def _stem(ix, word):
    """翻看时先不动的部分：到第一个词根或基词为止。整词用主题。"""
    sig = ix.sig[word]
    if not sig:
        return "topic:" + ix.words[word]["topic"]
    n = next((i for i, p in enumerate(sig) if ix.parts[p]["kind"] in ("root", "base")), 0)
    return sig[:n + 1]


def turn(word):
    """翻看时的上一个、下一个，和这一组的位置。"""
    i, n, of = index.spot[word]
    stem, w = _stem(index, word), index.words[word]
    return {"prev": index.line[i - 1] if i else None, "next": index.line[i + 1] if i + 1 < len(index.line) else None,
            "stem": [p["form"] for p in w["parts"][:len(stem)]] if w["parts"] else [], "topic": w["topic"], "n": n, "of": of}


def get(word):
    return index.words.get(word)


def mixed(word):
    """读音随词性变化，例如 contract。这类词靠搭配区分读音。"""
    return len({s["uk"] for s in index.words[word]["senses"]}) > 1


def echo(word, accent):
    """有没有读音相同的别的单词，例如 their 和 there。听写时要给出意思才分得开。"""
    if accent not in index.echo:
        by = defaultdict(set)
        for w in index.words.values():
            for s in w["senses"]:
                by[s[accent]].add(w["word"])
        index.echo[accent] = by
    return any(len(index.echo[accent][s[accent]]) > 1 for s in index.words[word]["senses"])


def _low(text):
    """去掉重音符号、改成小写，每个字符还是对应一个字符。"""
    return "".join(unicodedata.normalize("NFD", c)[0].lower()[:1] or c for c in text)


def _inflected(w):
    """有规律的变形：-s、-ed、-ing，含去 e、y 变 i、双写尾字母。"""
    out = {w + x for x in ("s", "es", "ed", "ing")}
    if w.endswith("e"):
        out |= {w + "d", w[:-1] + "ing"}
    if w.endswith("y"):
        out |= {w[:-1] + "ies", w[:-1] + "ied"}
    return out | {w + w[-1] + x for x in ("ed", "ing")}


def _ending(hit, pos):
    if hit.endswith("ing"):
        return "-ing 形式"
    if hit.endswith("ed"):
        return "过去式或过去分词"
    if hit.endswith("s") and pos in ("n.", "num."):
        return "复数"
    return "第三人称单数" if hit.endswith("s") and pos == "v." else "变形"


def locate(word, en, pos=""):
    """单词在搭配里的位置：[[开始, 结束, 词尾从哪里开始, 变形说明]]，以及是不是单词本身或它的变形。
    be targeted at 里是 target 加词尾 ed；写法变了的（biased 除外，如 allied）词尾从结束处算起，并注明是哪种变形。"""
    w, text = _low(word).strip(".!?"), _low(en)
    forms = {_low(f) for s in index.words[word]["senses"] for f in s["forms"]} | _inflected(w) | {w}
    side = lambda i: 0 <= i < len(text) and text[i].isalpha()
    spans = []
    for f in sorted(forms, key=len, reverse=True):
        for m in re.finditer(re.escape(f), text):
            a, b = m.span()
            if not side(a - 1) and not side(b) and all(b <= x or a >= y for x, y in spans):
                spans.append((a, b))
    sure = bool(spans)
    if not spans:           # 找不到就找最像的一个词：millennia、kitchenware
        for m in re.finditer(r"[^\W\d_]+", text):
            t = m.group()
            same = next((i for i, (x, y) in enumerate(zip(t, w)) if x != y), min(len(t), len(w)))
            if w in t and len(w) > 2:
                spans.append((m.start() + t.index(w), m.start() + t.index(w) + len(w)) if not t.startswith(w) else m.span())
            elif same >= 4 and same >= len(w) * .6:
                spans.append(m.span())
    out = []
    for a, b in sorted(spans):
        hit = text[a:b]
        tail = a + len(w) if hit.startswith(w) else b
        out.append([a, b, tail, "" if hit.startswith(w) else _ending(hit, pos)])
    return out, sure


def also(word):
    """单词同时是哪个动词的过去式、过去分词或现在分词，带一条搭配；不是就返回 None。"""
    a = index.words[word].get("also")
    return a and dict(a, coll=dict(a["coll"], at=locate(word, a["coll"]["en"], "v.")[0]))


def drill(sense, turn):
    """练一个词义用第几条搭配，每次轮换。先用能找到单词的搭配；没有搭配返回 None。"""
    word = sense["id"].rsplit("#", 1)[0]
    spots = [locate(word, c["en"], sense["pos"]) for c in sense["coll"]]
    good = [i for i, (at, sure) in enumerate(spots) if at and sure] or [i for i, (at, _) in enumerate(spots) if at]
    return good[turn % len(good)] if good else None


def core_senses(word):
    return [s for s in index.words[word]["senses"] if s["core"]]


def card_ids(word):
    return [s["id"] for s in core_senses(word)] + [word + "#spell"]


def group_key(word):
    """学新词时按什么分组：可拆的词按词根，整词按主题。"""
    w = index.words[word]
    if w["kind"] == "whole":
        return "topic:" + w["topic"]
    sig = index.sig[word]
    for kind in ("root", "base"):
        for pid in sig:
            if index.parts[pid]["kind"] == kind:
                return pid
    return sig[0]


def _form(word, pid):
    return next(p["form"] for p in index.words[word]["parts"] if p["part"] == pid)


def _options(before, kind, after):
    """某个位置可以换成哪些部件，换完必须是词库里真实存在的词。"""
    out = [{"part": pid, "form": _form(w, pid), "word": w, "meaning": index.parts[pid]["meanings"][0]}
           for pid, w in index.holes.get((before, kind, after), [])]
    if kind in ("prefix", "suffix"):
        for w in index.by_sig.get(before + after, []):
            out.insert(0, {"part": None, "form": "无", "word": w, "meaning": ""})
    return out


def slots(word):
    """学习页上前缀、词根、后缀三类位置。单词没有前缀或后缀时，给出一个“无”的位置。"""
    w = index.words[word]
    if w["kind"] == "whole":
        return []
    sig = index.sig[word]
    out = []
    for i, p in enumerate(w["parts"]):
        part = index.parts[p["part"]]
        near = defaultdict(set)
        for other in index.by_part[p["part"]]:
            for q in index.sig[other]:
                if q != p["part"]:
                    near[index.parts[q]["kind"]].add(q)
        out.append({
            "kind": part["kind"], "part": p["part"], "form": p["form"], "note": p.get("note", ""),
            "main": part["main"], "changed": p["form"].strip("-") != part["main"].strip("-"),
            "meanings": part["meanings"], "pos": part.get("pos", []), "origin": part["origin"],
            "homo": _homo(w, p, part),
            "tags": [{"kind": k, "name": KIND_NAME[k], "short": short, "count": len(near[k])}
                     for k, short in KIND_TAG.items() if near[k]],
            "options": _options(sig[:i], part["kind"], sig[i + 1:]),
        })
    kinds = [s["kind"] for s in out]
    before = "prefix" not in kinds and _empty("prefix", _options((), "prefix", sig))
    after = "suffix" not in kinds and _empty("suffix", _options(sig, "suffix", ()))
    joined = kinds.count("base") > 1          # 基词拼基词：加不了前缀、后缀时不留空位
    keep = lambda s: [s] if s and (s["addable"] or not joined) else []
    return keep(before) + out + keep(after)


def _empty(kind, options):
    return {"kind": kind, "part": None, "form": "", "options": options,
            "addable": sum(1 for o in options if o["part"])}


def _meaning(part):
    """部件的全部意思；基词按词性分开写。"""
    if not part.get("pos"):
        return "、".join(part["meanings"])
    by = {}
    for p, m in zip(part["pos"], part["meanings"]):
        by.setdefault(p, []).append(m)
    return "；".join(p + " " + "、".join(ms) for p, ms in by.items())


def _homo(w, p, part):
    """这个部件的写法如果也是单词，返回那个单词的全部意思，用来区分。"""
    used = {s["via"].get(p["part"], 0) for s in w["senses"]}
    for h in part.get("homo", []):
        same = used & set(h["at"]) if "at" in h else h["form"] == p["form"]     # 基词可能双写尾字母，按意思认
        if same and w["word"] != h["form"]:
            return h
    return None


def twins(word):
    """单词自己的页面：写法相同的词根、前缀、后缀。"""
    out = []
    for pid, h in index.homo.get(word, []):
        part = index.parts[pid]
        ex = [x for x in index.by_part[pid] if x != word and any(_homo(index.words[x], p, part) is h for p in index.words[x]["parts"] if p["part"] == pid)]
        if ex:
            used = {s["via"].get(pid, 0) for x in ex for s in index.words[x]["senses"]}     # 只写这种写法用到的意思
            ms = [m for i, m in enumerate(part["meanings"]) if i in (h.get("at") or used)]
            out.append({"kind": part["kind"], "main": part["main"], "meanings": ms, "near": h["near"], "words": ex[:3]})
    return out


def combos(word, part, kind):
    """点数量标签：列出能和 part 搭配的部件，分为直接换和需要同时换其他部件。
    词根或基词搭配基词时，at 写明基词拼在前面还是后面。"""
    sig, parts = index.sig[word], index.parts
    core = ("root", "base")          # 词根和基词占同一个位置，可以互换
    here = [i for i, q in enumerate(sig) if q != part and (parts[q]["kind"] == kind or (kind in core and parts[q]["kind"] in core))]
    spots = [(sig[:i], sig[i + 1:]) for i in here]
    if not here:
        spots = [((), sig)] * (kind != "suffix") + [(sig, ())] * (kind != "prefix")
    direct = {w for a, b in spots for _, w in index.holes.get((a, kind, b), [])}
    sided = kind == "base" and parts[part]["kind"] in core
    groups = {}
    for other in index.by_part.get(part, []):
        ids = index.sig[other]
        for i, pid in enumerate(ids):
            q = parts[pid]
            if q["kind"] != kind or pid == part:
                continue
            at = ("before" if i < ids.index(part) else "after") if sided else ""
            g = groups.setdefault((pid, at), {"part": pid, "main": q["main"], "meaning": _meaning(q), "at": at, "words": []})
            g["words"].append({"word": other, "zh": index.words[other]["senses"][0]["zh"],
                               "forms": [p["form"] for p in index.words[other]["parts"]],
                               "current": other == word, "direct": other in direct})
    return list(groups.values())


def _walk(start, step):
    """从 start 出发，沿 step 走到的所有词，不含 start。"""
    out, todo = {}, list(step(start))
    while todo:
        x = todo.pop(0)
        if x != start and x not in out:
            out[x] = True
            todo += step(x)
    return list(out)


def _by_pos(word):
    """单词的意思，按词性分行；同一词性取前两个词义。"""
    if word not in index.words:
        d = index.ext[word]
        return [{"pos": d["pos"], "zh": d["zh"]}]
    by = {}
    for s in index.words[word]["senses"]:
        by.setdefault(s["pos"], []).append(s["zh"])
    return [{"pos": p, "zh": "；".join(dict.fromkeys(zs[:2]))} for p, zs in by.items()]


def family(word):
    """派生词表：这个词、它的来源词，以及从同一个来源派生出的词。
    最上面是来源词，再是和这个词直接相关的，最后是其他的；每一段里常用的在前。"""
    up, down = (lambda x: index.up.get(x, [])), (lambda x: index.down.get(x, []))
    above, below = _walk(word, up), _walk(word, down)
    tops = [x for x in [word] + above if not up(x)] or [word]
    members = dict.fromkeys(tops + [word] + above + below + [x for t in tops for x in _walk(t, down)])
    if len(members) < 2:
        return []
    w = index.words[word]
    near, at = set(above + below + [word]), w.get("at", {}) if len(w["senses"]) > 1 else {}      # 只有一个词义就不用分
    order = {x: i for i, x in enumerate(members)}

    def rank(x):
        known = x in index.words
        return x not in tops, x not in near, not known, -index.words[x]["freq"] if known else 0, order[x]
    return [{"word": x, "senses": _by_pos(x), "known": x in index.words, "self": x == word, "sense": at.get(x)}
            for x in sorted(members, key=rank)]


_PAREN = re.compile("（[^（）]*）")
_WEAK = set("的地得使不无有是性人者物某在大小很被把令变成作")

# 逐条看过：字面像、其实不是同一个意思的
_APART = set(("advance 提前|annoyance 恼人的事|airborne 空中的|alternative 另外的|approach 接洽|arch 弓形|"
              "break 破晓|break 折断|break 断裂|clear 清澈的|clear 清亮的|clear 透明的|"
              "common 普遍的|communication 信息|copy 抄写|cost 价格|cover 包住|"
              "defender 后卫|degrade 贬低|drive 驱动|dull 暗淡的，迟钝的|dull 沉闷的|dump 扔掉|"
              "engage 交往|extent 长度|figure 外形|finance 资金|follow 听从|grave 庄重的|"
              "instructor 教员|invent 创造|involvement 介入|jolt 震动|joy 快乐|joy 欢乐|"
              "justice 法官|late 晚的|lean 倾向|legitimate 合理的|lose 失败|manner 神态|"
              "measure 尺度|moving 动人的|paper 文件|peaceful 温和的|plate 牌子|raise 使隆起|"
              "raise 饲养|recall 回忆|recovery 回升|reject 废弃物|return 回报|return 送回|"
              "roughly 粗糙地|settle 敲定|settle 确定|sharp 尖锐的|single 单个|single 单身者|"
              "slick 圆滑的|slide 滑动|smooth 平坦的|spring 弹性|stab 刺痛|tender 柔软的|"
              "tie 纽带|unit 部队").split("|"))


def _pieces(zh):
    """按“；”分开，括号里的不分。"""
    out, deep = [""], 0
    for c in zh:
        deep += (c == "（") - (c == "）")
        if c == "；" and deep <= 0:
            out.append("")
        else:
            out[-1] += c
    return [x for x in out if x]


def _alike(a, b):
    """两段中文意思有多像：0 到 1。去掉“使…”“…的”一样就算 1，否则看有几成的字相同。"""
    best = 0
    core = lambda x: re.sub("^(使|令|被)|(的|地)$", "", x)
    split = lambda z: {core(x) for y in (z, _PAREN.sub("", z), re.sub("[（）]", "", z)) for x in re.split("[，、；… ]+", y)} - {""}
    for x in split(a):
        for y in split(b):
            m, n = set(x) - _WEAK, set(y) - _WEAK
            one = ("不" in x or "无" in x or "非" in x) == ("不" in y or "无" in y or "非" in y)       # 一个肯定一个否定，不算像
            best = max(best, 1 if x == y else one and len(m & n) / max(len(m), len(n), 1))
    return best


def glosses(x):
    """近义词、反义词的全部意思：[词性, [[意思, 是不是和当前意思相关], …]]。
    找不准是哪一个时，把核对过的那个意思补在同词性的后面，标成相关。"""
    w = index.words.get(x["w"])
    if w is None:
        return [[x["pos"], [[x["zh"], True]]]]
    rows, hit, apart = {}, (0, None), x["w"] + " " + x["zh"] in _APART
    for s in w["senses"]:
        for z in _pieces(s["zh"]):
            like = _alike(x["zh"], z) if s["pos"] == x["pos"] else 0
            if not s["core"] and like < 1:
                continue
            row = rows.setdefault(s["pos"], [])
            if [z, False] in row:
                continue
            row.append([z, False])
            if like > hit[0]:
                hit = (like, row[-1])
            elif like == hit[0] and like < 1:
                hit = (like, None)          # 两个一样像，分不清
    if hit[1] and (hit[0] == 1 or hit[0] >= .5 and not apart):
        hit[1][1] = True
    else:
        rows.setdefault(x["pos"], []).append([x["zh"], True])
    return [[pos, row] for pos, row in rows.items()]


def related(word):
    """同根词（不含派生词表里已有的）和词库里的派生词。"""
    roots = [q for q in index.sig[word] if index.parts[q]["kind"] in ("root", "base")]
    same = [x for q in roots for x in index.by_part[q]]
    same += [index.parts[q]["main"] for q in roots
             if index.parts[q]["kind"] == "base" and index.parts[q]["main"] in index.words]
    kin = {d["word"] for d in family(word)} | {word}
    brief = lambda x: {"word": x, "pos": index.words[x]["senses"][0]["pos"], "zh": index.words[x]["senses"][0]["zh"]}
    derived = [x for x in _walk(word, lambda x: index.down.get(x, [])) if x in index.words]
    return ([brief(x) for x in dict.fromkeys(same) if x not in kin],
            [brief(x) for x in sorted(derived, key=lambda x: -index.words[x]["freq"])])
