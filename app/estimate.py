"""估算按某组设置学完全部单词要多少天。

用现在的进度往后模拟：每词只算一张卡，每次作答按记忆概率随机对错。
只是粗略估计，用来比较不同设置，不影响真实排期。
"""
import functools
import heapq
import random
from collections import deque

from . import db, fsrs, library, settings, study

LIMIT = 3650


def report(changes, only_today=False):
    """天数，以及天数是按哪些单词、每天几个算的。changes 是还没保存的修改。"""
    changes = {k: settings.CHECK[k](v) for k, v in changes.items()}
    first = dict(settings.current(), **changes)                                 # 今天的设置
    later = dict(settings.base(), **({} if only_today else changes))            # 明天起的设置
    left = len(study._fresh(later))
    return {"days": _days(first, later, left), "left": left, "other": len(study._unlearned()) - left,
            "today": first["new_per_day"], "per_day": later["new_per_day"]}


def _days(first, later, remaining):
    today = settings.today()
    if remaining == 0:
        return 0
    if later["new_per_day"] == 0:
        return None
    used = len(study.used_up(today))   # 今天已经用掉的名额
    reviewed = len(study.reviewed_words(today))
    known = tuple((r["due"] - today, r["s"], r["d"], r["last"] - today) for r in db.rows("""SELECT c.word, MIN(c.due) due, MIN(c.s) s, MAX(c.d) d, MAX(c.last) last FROM cards c
                                     JOIN state t ON t.word=c.word WHERE c.kind='sense' AND t.status='learning' AND t.relearn IS NULL GROUP BY c.word""") if r["s"] is not None)
    need = lambda s: (s["new_per_day"], s["review_cap"], s["backlog_limit"])
    return _simulate(need(first), need(later), later["retention"], remaining, used, reviewed, known, len(study.relearn_words()))


@functools.lru_cache(maxsize=32)
def _simulate(first, later, retention, remaining, used, reviewed, known, relearn):
    """逐天模拟。随机数固定，同样的情况结果一定相同，所以记住算过的：再次打开设置页不用重算。"""
    skip = 0 if first[0] > used else 1                              # 今天的新词学完了，就从明天数起
    rng = random.Random(1)
    cards, heap, again, fresh = {}, [], deque(), []
    for i, (due, st, d, last) in enumerate(known):
        cards[i] = [st, d, last]
        heapq.heappush(heap, (due, i))
    for _ in range(relearn):
        i = len(cards)
        cards[i] = [1.0, 6.0, -10]
        again.append(i)

    def answer(i, day):
        st, d, last = cards[i]
        ok = rng.random() < fsrs.retrievability(st, day - last)
        if day > last:
            st, d = fsrs.update(st, d, day - last, fsrs.GOOD if ok else fsrs.AGAIN)
        cards[i] = [st, d, day]
        heapq.heappush(heap, (day + fsrs.interval(st, retention), i))

    for day in range(LIMIT):
        per_day, review_cap, keep = later if day else first
        cap = review_cap or 10 ** 9
        done = 0 if day else reviewed
        for i in fresh:                     # 上次学的都考一遍，不占复习量
            answer(i, day)
        fresh = []
        while heap and heap[0][0] <= day and done < cap:
            answer(heapq.heappop(heap)[1], day)
            done += 1
        if keep is not None and review_cap:
            due = []
            while heap and heap[0][0] <= day:
                due.append(heapq.heappop(heap))
            move = max(0, len(due) - keep)
            again.extend(i for _, i in due[:move])
            for x in due[move:]:
                heapq.heappush(heap, x)
        quota = per_day if day else max(0, per_day - used)
        while again and quota:
            i = again.popleft()             # 重学的词从头算起
            st, d = fsrs.first(fsrs.GOOD)
            cards[i] = [st, d, day]
            fresh.append(i)
            quota -= 1
        for _ in range(min(quota, remaining)):
            i = len(cards)
            st, d = fsrs.first(fsrs.GOOD)
            cards[i] = [st, d, day]
            fresh.append(i)
            remaining -= 1
        if remaining == 0:
            return day + 1 - skip
    return -1      # 超过 10 年
