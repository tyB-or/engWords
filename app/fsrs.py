"""FSRS-6 排期。公式和默认参数与官方 py-fsrs 一致，间隔以天为单位。"""
import math

W = (0.212, 1.2931, 2.3065, 8.2956, 6.4133, 0.8334, 3.0194, 0.001, 1.8722, 0.1666,
     0.796, 1.4835, 0.0614, 0.2629, 1.6483, 0.6014, 1.8729, 0.5425, 0.0912, 0.0658, 0.1542)
AGAIN, HARD, GOOD, EASY = 1, 2, 3, 4
DECAY = -W[20]
FACTOR = 0.9 ** (1 / DECAY) - 1
MAX_INTERVAL = 36500


def retrievability(stability, elapsed):
    """过了 elapsed 天后还记得的概率。"""
    return (1 + FACTOR * max(0, elapsed) / stability) ** DECAY


def interval(stability, retention):
    days = stability / FACTOR * (retention ** (1 / DECAY) - 1)
    return min(max(round(days), 1), MAX_INTERVAL)


def _clamp_d(d):
    return min(max(d, 1.0), 10.0)


def _first_difficulty(rating):
    return W[4] - math.exp(W[5] * (rating - 1)) + 1


def first(rating):
    return max(W[rating - 1], 0.001), _clamp_d(_first_difficulty(rating))


def update(s, d, elapsed, rating):
    """隔天或更久之后再次作答，返回新的（稳定性，难度）。"""
    r = retrievability(s, elapsed)
    if rating == AGAIN:
        long_term = (W[11] * d ** -W[12] * ((s + 1) ** W[13] - 1) * math.exp((1 - r) * W[14]))
        new_s = min(long_term, s / math.exp(W[17] * W[18]))
    else:
        bonus = {HARD: W[15], EASY: W[16]}.get(rating, 1)
        new_s = s * (1 + math.exp(W[8]) * (11 - d) * s ** -W[9]
                     * (math.exp((1 - r) * W[10]) - 1) * bonus)
    damped = d + (10 - d) * (-W[6] * (rating - 3)) / 9
    new_d = _clamp_d(W[7] * _first_difficulty(EASY) + (1 - W[7]) * damped)
    return max(new_s, 0.001), new_d
