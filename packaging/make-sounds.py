"""合成 web/sound 里的 wav：5 种按键音，5 套提示音（写对、写错）。改了参数后重新运行：python3 packaging/make-sounds.py"""
import math
import pathlib
import random
import struct
import wave

RATE = 44100
OUT = pathlib.Path(__file__).resolve().parent.parent / "web" / "sound"
TAU = math.tau


def tone(f, dur, decay, amp=1.0, at=0.0, to=None, shape="sine"):
    """一个会衰减的音。to 是滑到的频率，decay 是衰减到约三分之一要几秒。"""
    out, phase = [0.0] * int((at + dur) * RATE), 0.0
    for i in range(int(dur * RATE)):
        t = i / RATE
        phase += TAU * (f if to is None else f * (to / f) ** (t / dur)) / RATE
        v = math.sin(phase)
        if shape == "square":
            v = sum(math.sin(k * phase) / k for k in (1, 3, 5, 7))
        out[int(at * RATE) + i] = amp * v * math.exp(-t / decay) * min(1, t / 0.001)
    return out


def noise(dur, decay, low, high, amp=1.0, at=0.0):
    """一小段噪声，只留 low 到 high 之间的频率：敲击的质感。"""
    rnd, a, b = random.Random(7), 1 - math.exp(-TAU * high / RATE), 1 - math.exp(-TAU * low / RATE)
    out, x, y = [0.0] * int((at + dur) * RATE), 0.0, 0.0
    for i in range(int(dur * RATE)):
        x += a * (rnd.uniform(-1, 1) - x)
        y += b * (x - y)
        out[int(at * RATE) + i] = amp * (x - y) * math.exp(-i / RATE / decay)
    return out


def bell(f, at=0.0, amp=1.0, dur=0.42, parts=((1, 1, .16), (2.76, .35, .07), (5.4, .15, .03))):
    return [tone(f * k, dur, d, amp * a, at) for k, a, d in parts]


def wood(f, at=0.0, amp=1.0):
    return bell(f, at, amp, 0.3, ((1, 1, .07), (3.93, .3, .02), (9.2, .08, .008)))


def piano(f, at=0.0, amp=1.0, dur=0.45):
    return bell(f, at, amp, dur, ((1, 1, .2), (2.001, .5, .13), (3.004, .28, .09), (4.01, .14, .06), (5.02, .07, .04)))


KEYS = {
    "click": [noise(.03, .003, 2500, 12000, 1.0), tone(3600, .02, .003, .35), noise(.03, .004, 1800, 9000, .7, .022), tone(240, .05, .012, .3, .022)],
    "thock": [tone(210, .11, .022, 1.0, to=130), noise(.05, .007, 300, 1800, 1.1), tone(620, .04, .008, .25)],
    "block": [tone(880, .09, .014, 1.0), tone(1390, .06, .009, .5), noise(.015, .002, 1500, 7000, .5)],
    "bubble": [tone(420, .075, .035, 1.0, to=1050)],
    "typewriter": [noise(.05, .006, 1200, 9000, 1.0), tone(2350, .09, .018, .22), tone(3170, .08, .012, .16), tone(170, .07, .016, .8, .008)],
}
CUES = {        # 每套是 写对, 写错
    "bell": (bell(1319) + bell(1976, .09, .9, .5), bell(740, dur=.2) + bell(554, .07, .9, .25)),
    "marimba": (wood(523) + wood(659, .08) + wood(784, .16), wood(330) + wood(262, .07)),
    "game": ([tone(988, .08, .2, .8, shape="square"), tone(1319, .28, .1, .8, .08, shape="square")], [tone(311, .07, .2, .8, shape="square"), tone(208, .12, .07, .9, .07, shape="square")]),
    "piano": (piano(523, 0, .9) + piano(659, .07, .9) + piano(784, .14), piano(196, 0, 1, .28) + piano(208, 0, .9, .28)),
    "soft": ([tone(587, .22, .1, .9), tone(880, .32, .13, .8, .09)], [tone(392, .2, .06, 1.0, to=294)]),
}


def save(name, parts, loud):
    """混在一起，把最响的 30 毫秒调到同样的响度，结尾收平，写成 wav。"""
    n = max(map(len, parts))
    mix = [sum(p[i] for p in parts if i < len(p)) for i in range(n)]
    k = min(n, int(.03 * RATE))
    rms = max(math.sqrt(sum(x * x for x in mix[i:i + k]) / k) for i in range(0, n - k + 1, 200))
    gain = min(loud / rms, .89 / max(map(abs, mix)))
    fade = int(.008 * RATE)
    data = [int(32767 * x * gain * min(1, (n - 1 - i) / fade)) for i, x in enumerate(mix)]
    with wave.open(str(OUT / (name + ".wav")), "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", ""))
        w.writeframes(struct.pack("<%dh" % n, *data))


if __name__ == "__main__":
    for key, parts in KEYS.items():
        save(key, parts, .08)
    for key, (right, wrong) in CUES.items():
        save(key + "-right", right, .15)
        save(key + "-wrong", wrong, .1)
