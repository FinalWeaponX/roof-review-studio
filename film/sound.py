"""Sound for the launch film, synthesized from scratch with NumPy: no samples.

Two layers:

* Sound effects placed on the picture's own action times (clicks, points settling,
  the line drawing across the mask, view switches, the adopt sweep, undo and redo,
  the logo's steps and nodes). Each effect is panned to where it happens on screen.
* An original score: a slow pad progression in D major with a quiet plucked pulse
  that enters with the curved roof and resolves on the logo.

render.py calls effects() with the event list and score() with the film's sections.
"""
import numpy as np

SR = 48000
NOTE = {n: i for i, n in enumerate("C C# D D# E F F# G G# A A# B".split())}


def hz(name, octave):
    return 440.0 * 2 ** ((NOTE[name] + 12 * (octave + 1) - 69) / 12)


def _t(seconds):
    return np.arange(int(seconds * SR)) / SR


def _fade(x, attack=.002, release=.01):
    a, r = max(1, int(attack * SR)), max(1, int(release * SR))
    x = x.copy()
    x[:a] *= np.linspace(0, 1, a)
    x[-r:] *= np.linspace(1, 0, r)
    return x


def _noise(n, seed):
    return np.random.default_rng(seed).standard_normal(n)


def _bandpass_sweep(noise, f0, f1, q=4.0):
    """A resonant state-variable filter whose centre glides from f0 to f1."""
    n = len(noise)
    freqs = f0 * (f1 / f0) ** np.linspace(0, 1, n)
    out = np.zeros(n)
    low = band = 0.0
    damp = 1 / q
    g_all = 2 * np.sin(np.pi * np.minimum(freqs, SR / 6) / SR)
    for i in range(n):
        g = g_all[i]
        high = noise[i] - low - damp * band
        band += g * high
        low += g * band
        out[i] = band
    return out


def _lowpass(x, cutoff):
    a = np.exp(-2 * np.pi * cutoff / SR)
    out = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc = (1 - a) * v + a * acc
        out[i] = acc
    return out


# ---- effects ---------------------------------------------------------------------
def tick(freq=2400, length=.05, seed=1):
    """A short, dry UI tick: a click of filtered noise with a tiny pitched body."""
    t = _t(length)
    body = np.sin(2 * np.pi * freq * t) * np.exp(-t / .006)
    click = _noise(len(t), seed) * np.exp(-t / .0015) * .5
    return _fade(body * .7 + click, .0005, .005)


def press(seed=2):
    """A soft press: lower and rounder than a tick."""
    t = _t(.09)
    body = np.sin(2 * np.pi * 820 * t) * np.exp(-t / .012) + .5 * np.sin(2 * np.pi * 1640 * t) * np.exp(-t / .007)
    click = _noise(len(t), seed) * np.exp(-t / .002) * .35
    return _fade(body * .55 + click, .0008, .01)


def pluck(freq, length=1.2, bright=1.0):
    """A glassy pluck: inharmonic partials with fast decay, like a struck glass rod."""
    t = _t(length)
    partials = [(1, 1.0, .42), (2.0, .32 * bright, .2), (2.76, .12 * bright, .12), (5.4, .05 * bright, .05)]
    out = sum(a * np.exp(-t / d) * np.sin(2 * np.pi * freq * r * t) for r, a, d in partials)
    return _fade(out, .001, .05)


def chime(freq, length=3.5):
    t = _t(length)
    partials = [(1, 1.0, 1.4), (2.0, .3, .9), (3.01, .14, .6), (5.43, .05, .3)]
    out = sum(a * np.exp(-t / d) * np.sin(2 * np.pi * freq * r * t) for r, a, d in partials)
    return _fade(out, .003, .2)


def whoosh(length, f0, f1, seed=3, q=2.2, shape=.45):
    """Filtered air that sweeps from f0 to f1; peaks at `shape` of its length."""
    n = int(length * SR)
    air = _bandpass_sweep(_noise(n, seed), f0, f1, q)
    x = np.linspace(0, 1, n)
    env = np.where(x < shape, (x / shape) ** 2, ((1 - x) / (1 - shape)) ** 1.6)
    out = air * env
    return out / (np.abs(out).max() + 1e-9)


def swish(length=1.2, seed=4):
    """The line drawing across the mask: rising air plus a thin tone that climbs a fifth."""
    t = _t(length)
    air = whoosh(length, 700, 5200, seed, q=3.0, shape=.85)
    phase = 2 * np.pi * np.cumsum(hz("A", 4) * (1.5 ** (t / length))) / SR
    tone = np.sin(phase) * (t / length) ** 2 * .35
    return air * .7 + tone


def sub_drop(length=1.6, f0=90, f1=38):
    t = _t(length)
    phase = 2 * np.pi * np.cumsum(f0 * (f1 / f0) ** (t / length)) / SR
    return _fade(np.sin(phase) * np.exp(-t / (length * .45)), .01, .2)


def thump(freq=55, length=.5):
    t = _t(length)
    return _fade(np.sin(2 * np.pi * freq * t * (1 + .6 * np.exp(-t / .03))) * np.exp(-t / .12), .001, .05)


def shimmer(length=1.0, seed=5):
    """A light glint: high partials with a quick tremolo."""
    t = _t(length)
    out = sum(np.sin(2 * np.pi * f * t + i) for i, f in enumerate((3520, 4186, 5274, 6272)))
    env = np.sin(np.pi * np.clip(t / length, 0, 1)) ** 2 * (1 + .4 * np.sin(2 * np.pi * 14 * t))
    return _fade(out * env * .25 + _bandpass_sweep(_noise(len(t), seed), 7000, 9000, 6) * env * .3, .01, .05)


def slide(length=.32, up=True, seed=6):
    """A view switch: a short glassy slide whose pitch follows the direction of travel."""
    f0, f1 = (900, 1700) if up else (1700, 900)
    return whoosh(length, f0, f1, seed, q=5, shape=.35) * .8 + np.pad(tick(1900, .04), (0, int(length * SR) - int(.04 * SR)))


def pop(freq=660):
    t = _t(.16)
    sweep = 2 * np.pi * np.cumsum(freq * (1 + 1.2 * np.exp(-t / .012))) / SR
    return _fade(np.sin(sweep) * np.exp(-t / .045), .0005, .02)


def rewind(length=.45, seed=7):
    """Undo: air that falls; redo uses forward()."""
    return whoosh(length, 3200, 500, seed, q=3, shape=.25)


def forward(length=.45, seed=8):
    return whoosh(length, 600, 3400, seed, q=3, shape=.7)


def riser(length=2.0, seed=9):
    return whoosh(length, 200, 2400, seed, q=1.6, shape=.96)


EFFECTS = {
    "tick": lambda **k: tick(k.get("freq", 2400)),
    "press": lambda **k: press(),
    "pluck": lambda **k: pluck(k["freq"], k.get("length", 1.2), k.get("bright", 1.0)),
    "chime": lambda **k: chime(k["freq"], k.get("length", 3.5)),
    "whoosh": lambda **k: whoosh(k["length"], k["f0"], k["f1"], k.get("seed", 3), k.get("q", 2.2), k.get("shape", .45)),
    "swish": lambda **k: swish(k.get("length", 1.2)),
    "sub_drop": lambda **k: sub_drop(k.get("length", 1.6)),
    "thump": lambda **k: thump(k.get("freq", 55)),
    "shimmer": lambda **k: shimmer(k.get("length", 1.0)),
    "slide": lambda **k: slide(k.get("length", .32), k.get("up", True)),
    "pop": lambda **k: pop(k.get("freq", 660)),
    "rewind": lambda **k: rewind(),
    "forward": lambda **k: forward(),
    "riser": lambda **k: riser(k.get("length", 2.0)),
}


def _place(mix, at, mono, gain=1.0, pan=0.5, pan_end=None):
    s0 = int(at * SR)
    if s0 >= len(mix):
        return
    mono = mono[: len(mix) - max(0, s0)]
    if s0 < 0:
        mono, s0 = mono[-s0:], 0
    n = len(mono)
    p = np.full(n, pan) if pan_end is None else np.linspace(pan, pan_end, n)
    mix[s0:s0 + n, 0] += mono * gain * np.cos(p * np.pi / 2)
    mix[s0:s0 + n, 1] += mono * gain * np.sin(p * np.pi / 2)


def _reverb(signal, seconds=2.6, seed=3, predelay=.018):
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    ir = rng.standard_normal((n, 2)) * np.exp(-np.arange(n) / SR * 6.9 / seconds)[:, None]
    ir[: int(predelay * SR)] = 0
    ir /= np.sqrt((ir ** 2).sum(axis=0))
    size = 1 << int(np.ceil(np.log2(len(signal) + n)))
    return np.stack([np.fft.irfft(np.fft.rfft(signal[:, c], size) * np.fft.rfft(ir[:, c], size), size)[: len(signal)]
                     for c in range(2)], axis=1)


def effects(duration, events):
    """events: dicts with at, kind, gain (dB), pan 0..1 (left..right), optional pan_end and params."""
    mix = np.zeros((int(duration * SR), 2))
    for e in events:
        params = {k: v for k, v in e.items() if k not in ("at", "kind", "gain", "pan", "pan_end", "note")}
        sound = EFFECTS[e["kind"]](**params)
        _place(mix, e["at"], sound, 10 ** (e.get("gain", -12) / 20), e.get("pan", .5), e.get("pan_end"))
    wet = _reverb(mix, 1.8, seed=11)
    return mix * .85 + wet * .32


# ---- score -----------------------------------------------------------------------
def _pad(freq, n, rng):
    t = np.arange(n) / SR
    out = np.zeros(n)
    for detune in (-0.0018, 0.0, 0.0021):
        f = freq * (1 + detune)
        phase = rng.uniform(0, 2 * np.pi)
        vib = 0.0008 * np.sin(2 * np.pi * rng.uniform(.07, .15) * t)
        out += np.sin(2 * np.pi * f * t * (1 + vib) + phase)
        out += 0.18 * np.sin(4 * np.pi * f * t + phase * 1.3)
    breathe = 0.85 + 0.15 * np.sin(2 * np.pi * rng.uniform(.05, .1) * t + rng.uniform(0, 6))
    return out * breathe / 3


def _env(n, attack, release):
    env = np.ones(n)
    a, r = min(n, int(attack * SR)), min(n, int(release * SR))
    env[:a] = np.sin(np.linspace(0, np.pi / 2, a)) ** 2
    if r:
        env[-r:] *= np.cos(np.linspace(0, np.pi / 2, r)) ** 2
    return env


VOICINGS = {
    "I": [("D", 3), ("A", 3), ("E", 4), ("F#", 4), ("C#", 5)],
    "vi": [("B", 2), ("F#", 3), ("D", 4), ("A", 4), ("E", 5)],
    "IV": [("G", 2), ("D", 3), ("B", 3), ("F#", 4), ("A", 4)],
    "V": [("A", 2), ("E", 3), ("C#", 4), ("E", 4), ("B", 4)],
    "Isus": [("D", 3), ("A", 3), ("E", 4), ("G", 4), ("B", 4)],
    "Ifinal": [("D", 2), ("A", 2), ("F#", 3), ("E", 4), ("A", 4), ("D", 5)],
}
ARP = {  # the pulse picks notes from these, one per beat
    "I": [("D", 5), ("A", 4), ("F#", 5), ("E", 5)],
    "vi": [("B", 4), ("F#", 4), ("D", 5), ("E", 5)],
    "IV": [("G", 4), ("D", 5), ("B", 4), ("A", 4)],
    "V": [("A", 4), ("E", 5), ("C#", 5), ("B", 4)],
    "Isus": [("D", 5), ("A", 4), ("G", 5), ("E", 5)],
    "Ifinal": [("D", 5), ("A", 5)],
}


def score(duration, chords, pulse, bpm=96, seed=7):
    """chords: [(start, name)], pulse: [(start, end, level)] for the plucked pulse."""
    rng = np.random.default_rng(seed)
    total = int(duration * SR)
    mix = np.zeros((total, 2))
    bounds = [c[0] for c in chords] + [duration]
    for (start, name), end in zip(chords, bounds[1:]):
        s0 = int(start * SR)
        tail = 2.0 if end < duration else 0.0
        n = min(total, int((end + tail) * SR)) - s0
        voicing = VOICINGS[name]
        for i, (note, octave) in enumerate(voicing):
            tone = _pad(hz(note, octave), n, rng) * _env(n, 1.6 if start else 2.4, min(2.2, n / SR / 2))
            pan = (i / max(1, len(voicing) - 1)) * .6 + .2
            level = .05 if octave <= 2 else .042 if octave == 3 else .03
            mix[s0:s0 + n, 0] += tone * level * np.sqrt(1 - pan)
            mix[s0:s0 + n, 1] += tone * level * np.sqrt(pan)
    beat = 60 / bpm
    for start, end, level in pulse:
        t = start
        k = 0
        while t < end - .05:
            name = [c for c in chords if c[0] <= t + 1e-6][-1][1]
            note, octave = ARP[name][k % len(ARP[name])]
            accent = 1.0 if k % 4 == 0 else .72
            p = pluck(hz(note, octave), 1.4, .6) * level * accent
            pan = .35 + .3 * ((k * 5) % 7) / 6
            _place(mix, t, p, 1.0, pan)
            if k % 4 == 0:
                _place(mix, t, thump(hz("D", 1) * 1.0, .5) * level * .9, 1.0, .5)
            t += beat / 2 if level > 0 else beat
            k += 1
    wet = _reverb(mix, 3.4, seed=seed)
    out = .7 * mix + .55 * wet
    fade = int(2.4 * SR)
    out[-fade:] *= np.linspace(1, 0, fade)[:, None] ** 2
    out[: int(.8 * SR)] *= np.linspace(0, 1, int(.8 * SR))[:, None]
    return out / (np.abs(out).max() + 1e-9) * .5
