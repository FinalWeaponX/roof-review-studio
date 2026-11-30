"""Sound for the launch film, synthesized from scratch with NumPy: no samples.

Two layers:

* Sound effects placed on the picture's own action times (clicks, points settling, the
  line drawing across the mask, view switches, the accept sweep, undo and redo, the logo's
  steps and nodes). Every effect is soft and rounded: felt mallets, low taps and air,
  nothing above the upper midrange, and the whole effects bus is gently low-passed.
* An original score in D major. The chord voicings and the arpeggio notes are the ones of
  the first cut; the arrangement around them is new: a warm pad throughout, a felt-mallet
  arpeggio that thins and thickens with the picture, a string ensemble and a round bass for
  the middle of the film, and a soft kick only where the film builds.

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
    x[:a] *= np.sin(np.linspace(0, np.pi / 2, a)) ** 2
    x[-r:] *= np.cos(np.linspace(0, np.pi / 2, r)) ** 2
    return x


def _noise(n, seed):
    return np.random.default_rng(seed).standard_normal(n)


def lowpass(x, cutoff, order=2):
    """Zero-phase Butterworth-shaped low-pass in the frequency domain (any length, any channels)."""
    n = x.shape[0]
    size = 1 << int(np.ceil(np.log2(n + 1)))
    f = np.fft.rfftfreq(size, 1 / SR)
    gain = 1 / np.sqrt(1 + (f / cutoff) ** (2 * order))
    spec = np.fft.rfft(x, size, axis=0)
    spec *= gain if x.ndim == 1 else gain[:, None]
    return np.fft.irfft(spec, size, axis=0)[:n]


def highpass(x, cutoff, order=2):
    return x - lowpass(x, cutoff, order)


def _band_sweep(noise, f0, f1, width=1.0):
    """Noise whose band glides from f0 to f1: a short-time spectral mask, smooth and unresonant."""
    n = len(noise)
    hop, win = 512, 2048
    window = np.hanning(win)
    frames = max(1, (n - win) // hop + 2)
    padded = np.concatenate([noise, np.zeros(win + hop)])
    out = np.zeros(len(padded))
    norm = np.zeros(len(padded))
    freqs = np.fft.rfftfreq(win, 1 / SR)
    for k in range(frames):
        s = k * hop
        u = min(1, s / max(1, n))
        fc = f0 * (f1 / f0) ** u
        mask = np.exp(-.5 * (np.log2(np.maximum(freqs, 1) / fc) / (width * .5)) ** 2)
        seg = np.fft.irfft(np.fft.rfft(padded[s:s + win] * window) * mask, win)
        out[s:s + win] += seg * window
        norm[s:s + win] += window ** 2
    return (out / np.maximum(norm, 1e-6))[:n]


# ---- effects ---------------------------------------------------------------------
def tap(freq=640, length=.07, seed=1):
    """A soft, low UI tap: a rounded body and a breath of low-passed noise."""
    t = _t(length)
    body = np.sin(2 * np.pi * freq * t) * np.exp(-t / .012) + .25 * np.sin(4 * np.pi * freq * t) * np.exp(-t / .006)
    breath = lowpass(_noise(len(t), seed), 1600) * np.exp(-t / .004) * .6
    return _fade(lowpass(body * .7 + breath, 3200), .0015, .01)


def press(freq=520, seed=2):
    """A press: lower and rounder than a tap, with a touch more body."""
    t = _t(.12)
    body = np.sin(2 * np.pi * freq * t) * np.exp(-t / .02) + .3 * np.sin(2 * np.pi * freq * 1.5 * t) * np.exp(-t / .01)
    breath = lowpass(_noise(len(t), seed), 1200) * np.exp(-t / .005) * .5
    return _fade(lowpass(body * .6 + breath, 2800), .002, .015)


def mallet(freq, length=1.4, bright=1.0):
    """A felt mallet on a warm bar: a soft attack, a strong fundamental and a little octave."""
    t = _t(length)
    partials = [(1, 1.0, .55), (2.0, .16 * bright, .28), (3.0, .05 * bright, .14), (4.0, .015 * bright, .08)]
    out = sum(a * np.exp(-t / (d * length / 1.4)) * np.sin(2 * np.pi * freq * r * t) for r, a, d in partials)
    felt = lowpass(_noise(len(t), int(freq)), 900) * np.exp(-t / .006) * .08
    return _fade(lowpass(out + felt, 3600), .004, .08)


def bell(freq, length=3.5):
    """A soft bloom for an accepted outline: two close voices, slow attack, long decay."""
    t = _t(length)
    out = np.zeros(len(t))
    for detune, amp in ((1.0, 1.0), (1.0028, .7)):
        f = freq * detune
        out += amp * (np.sin(2 * np.pi * f * t) * np.exp(-t / (length * .4))
                      + .22 * np.sin(4 * np.pi * f * t) * np.exp(-t / (length * .22))
                      + .06 * np.sin(6 * np.pi * f * t) * np.exp(-t / (length * .12)))
    return _fade(lowpass(out / 1.7, 3000), .012, .3)


def air(length, f0, f1, seed=3, width=1.1, shape=.45):
    """Moving air that glides from f0 to f1 (both kept low); peaks at `shape` of its length."""
    f0, f1 = min(f0, 2200), min(f1, 2200)
    n = int(length * SR)
    sweep = _band_sweep(_noise(n, seed), f0, f1, width)
    x = np.linspace(0, 1, n)
    env = np.where(x < shape, np.sin(np.pi / 2 * np.clip(x / shape, 0, 1)) ** 2,
                   np.cos(np.pi / 2 * np.clip((x - shape) / (1 - shape), 0, 1)) ** 1.6)
    out = lowpass(sweep * env, 4000)
    return out / (np.abs(out).max() + 1e-9)


def draw(length=1.6, seed=4):
    """The line drawing across the edge: rising air under a warm tone that climbs a fifth."""
    t = _t(length)
    breath = air(length, 260, 1500, seed, 1.3, shape=.8)
    phase = 2 * np.pi * np.cumsum(hz("A", 3) * (1.5 ** (t / length))) / SR
    tone = (np.sin(phase) + .2 * np.sin(2 * phase)) * np.sin(np.pi / 2 * np.clip(t / length, 0, 1)) ** 2 * .5
    return _fade(breath * .55 + lowpass(tone, 2000), .02, .2)


def sub_drop(length=1.6, f0=90, f1=38):
    t = _t(length)
    phase = 2 * np.pi * np.cumsum(f0 * (f1 / f0) ** (t / length)) / SR
    return _fade(np.sin(phase) * np.exp(-t / (length * .45)), .01, .2)


def thump(freq=55, length=.5):
    t = _t(length)
    return _fade(np.sin(2 * np.pi * freq * t * (1 + .5 * np.exp(-t / .03))) * np.exp(-t / .14), .003, .05)


def swell(length=2.5, seed=9):
    """A soft rise into a reveal: low air and a hum that grow and stop just before the beat."""
    t = _t(length)
    x = t / length
    env = np.sin(np.pi / 2 * x) ** 3
    breath = air(length, 180, 900, seed, 1.4, shape=.97)
    hum = sum(np.sin(2 * np.pi * hz(n, o) * t) for n, o in (("D", 3), ("A", 3))) * env * .25
    return _fade(breath * env * .8 + hum, .05, .06)


def slide(length=.34, up=True, seed=6):
    """A view switch: a short breath whose pitch follows the direction of travel, and a tap."""
    f0, f1 = (420, 980) if up else (980, 420)
    out = air(length, f0, f1, seed, 1.0, shape=.4) * .8
    out[: int(.07 * SR)] += tap(600)[: int(.07 * SR)] * .9
    return out


def rewind(length=.5, seed=7):
    """Undo: air that falls; redo uses forward()."""
    return air(length, 1700, 380, seed, 1.0, shape=.3)


def forward(length=.5, seed=8):
    return air(length, 380, 1700, seed, 1.0, shape=.7)


EFFECTS = {
    "tap": lambda **k: tap(k.get("freq", 640)),
    "press": lambda **k: press(k.get("freq", 520)),
    "mallet": lambda **k: mallet(k["freq"], k.get("length", 1.4), k.get("bright", 1.0)),
    "bell": lambda **k: bell(k["freq"], k.get("length", 3.5)),
    "air": lambda **k: air(k["length"], k["f0"], k["f1"], k.get("seed", 3), k.get("width", 1.1), k.get("shape", .45)),
    "draw": lambda **k: draw(k.get("length", 1.6)),
    "sub_drop": lambda **k: sub_drop(k.get("length", 1.6)),
    "thump": lambda **k: thump(k.get("freq", 55)),
    "swell": lambda **k: swell(k.get("length", 2.5)),
    "slide": lambda **k: slide(k.get("length", .34), k.get("up", True)),
    "rewind": lambda **k: rewind(),
    "forward": lambda **k: forward(),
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


def _reverb(signal, seconds=2.6, seed=3, predelay=.02, damp=5000):
    """Convolution with a decaying noise tail whose highs die away faster than its lows."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    ir = rng.standard_normal((n, 2)) * np.exp(-np.arange(n) / SR * 6.9 / seconds)[:, None]
    ir = lowpass(ir, damp, 1)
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
    wet = _reverb(mix, 2.0, seed=11, damp=3500)
    return lowpass(mix * .85 + wet * .34, 6500, 2)


# ---- score -----------------------------------------------------------------------
VOICINGS = {
    "I": [("D", 3), ("A", 3), ("E", 4), ("F#", 4), ("C#", 5)],
    "vi": [("B", 2), ("F#", 3), ("D", 4), ("A", 4), ("E", 5)],
    "IV": [("G", 2), ("D", 3), ("B", 3), ("F#", 4), ("A", 4)],
    "V": [("A", 2), ("E", 3), ("C#", 4), ("E", 4), ("B", 4)],
    "Isus": [("D", 3), ("A", 3), ("E", 4), ("G", 4), ("B", 4)],
    "Ifinal": [("D", 2), ("A", 2), ("F#", 3), ("E", 4), ("A", 4), ("D", 5)],
}
ARP = {  # the arpeggio picks notes from these, one per step
    "I": [("D", 5), ("A", 4), ("F#", 5), ("E", 5)],
    "vi": [("B", 4), ("F#", 4), ("D", 5), ("E", 5)],
    "IV": [("G", 4), ("D", 5), ("B", 4), ("A", 4)],
    "V": [("A", 4), ("E", 5), ("C#", 5), ("B", 4)],
    "Isus": [("D", 5), ("A", 4), ("G", 5), ("E", 5)],
    "Ifinal": [("D", 5), ("A", 5)],
}
ROOT = {"I": ("D", 2), "vi": ("B", 1), "IV": ("G", 1), "V": ("A", 1), "Isus": ("D", 2), "Ifinal": ("D", 2)}


def _table(harmonics, tilt=1.0, size=4096):
    ph = np.arange(size) / size
    wave = sum(np.sin(2 * np.pi * n * ph) / n ** tilt for n in range(1, harmonics + 1))
    return np.append(wave / np.abs(wave).max(), wave[0] / np.abs(wave).max())


PAD_TABLE = _table(6, 1.6)
STRING_TABLE = _table(10, 1.1)


def _osc(table, freq, n, rng, vib_depth=.0015, vib_rate=(.08, .16), start=0.0):
    t = start + np.arange(n) / SR
    vib = vib_depth * np.sin(2 * np.pi * rng.uniform(*vib_rate) * t + rng.uniform(0, 6))
    phase = (np.cumsum(freq * (1 + vib)) / SR + rng.uniform(0, 1)) % 1
    return np.interp(phase * (len(table) - 1), np.arange(len(table)), table)


def _env(n, attack, release):
    env = np.ones(n)
    a, r = min(n, int(attack * SR)), min(n, int(release * SR))
    env[:a] = np.sin(np.linspace(0, np.pi / 2, a)) ** 2
    if r:
        env[-r:] *= np.cos(np.linspace(0, np.pi / 2, r)) ** 2
    return env


def _level(t, spans):
    """A layer's level at times t from [(start, end, level)] spans with soft two-second ramps."""
    out = np.zeros_like(t)
    for a, b, lvl in spans:
        up = np.clip((t - a) / 2.0, 0, 1)
        down = np.clip((b - t) / 2.0, 0, 1)
        out = np.maximum(out, lvl * np.sin(np.pi / 2 * np.minimum(up, down)) ** 2)
    return out


def score(duration, chords, layers, bpm=96, seed=7):
    """chords: [(start, name)]; layers: {name: [(start, end, level)]} for arp, arp8, strings, bass and kick."""
    rng = np.random.default_rng(seed)
    total = int(duration * SR)
    pad = np.zeros((total, 2))
    strings = np.zeros((total, 2))
    bass = np.zeros(total)
    bounds = [c[0] for c in chords] + [duration]
    for (start, name), end in zip(chords, bounds[1:]):
        s0 = int(start * SR)
        tail = 2.4 if end < duration else 0.0
        n = min(total, int((end + tail) * SR)) - s0
        voicing = VOICINGS[name]
        for i, (note, octave) in enumerate(voicing):
            f = hz(note, octave)
            pan = (i / max(1, len(voicing) - 1)) * .6 + .2
            env = _env(n, 1.8 if start else 3.0, min(2.4, n / SR / 2))
            tone = sum(_osc(PAD_TABLE, f * d, n, rng) for d in (.9985, 1.0, 1.0017)) / 3 * env
            level = .05 if octave <= 2 else .042 if octave == 3 else .032
            pad[s0:s0 + n, 0] += tone * level * np.sqrt(1 - pan)
            pad[s0:s0 + n, 1] += tone * level * np.sqrt(pan)
            if octave >= 3:
                s = sum(_osc(STRING_TABLE, f * d, n, rng, .004, (4.6, 5.4)) for d in (.997, 1.0, 1.003)) / 3
                s *= _env(n, 1.2, min(2.0, n / SR / 2))
                strings[s0:s0 + n, 0] += s * .03 * np.sqrt(1 - pan)
                strings[s0:s0 + n, 1] += s * .03 * np.sqrt(pan)
        note, octave = ROOT[name]
        f = hz(note, octave)
        t = np.arange(n) / SR
        b = (np.sin(2 * np.pi * f * t) + .28 * np.sin(4 * np.pi * f * t) + .08 * np.sin(6 * np.pi * f * t))
        bass[s0:s0 + n] += b * _env(n, .5, min(1.6, n / SR / 2)) * .09
    times = np.arange(total) / SR
    strings = lowpass(strings, 2600) * _level(times, layers.get("strings", []))[:, None]
    bass = lowpass(bass, 400) * _level(times, layers.get("bass", []))
    mix = lowpass(pad, 3200)
    mix += strings
    mix += bass[:, None] * .9
    # The felt-mallet arpeggio: quarter notes where "arp" is up, eighths where "arp8" is up.
    beat = 60 / bpm
    hits = np.zeros((total, 2))
    k = 0
    t = 0.0
    while t < duration - .1:
        quarter = _level(np.array([t]), layers.get("arp", []))[0]
        eighth = _level(np.array([t]), layers.get("arp8", []))[0]
        on_beat = abs((t / beat) - round(t / beat)) < 1e-6
        level = max(quarter if on_beat else 0, eighth)
        if level > .01:
            name = [c for c in chords if c[0] <= t + 1e-6][-1][1]
            note, octave = ARP[name][k % len(ARP[name])]
            accent = 1.0 if k % 4 == 0 else .7 + .1 * rng.uniform()
            _place(hits, t, mallet(hz(note, octave), 1.6, .8) * level * accent * .32, 1.0, .32 + .36 * ((k * 5) % 7) / 6)
            k += 1
        t = round(t + beat / 2, 6)
    mix += hits
    # A soft kick on beats one and three where the film builds.
    kicks = np.zeros(total)
    t = 0.0
    while t < duration - .1:
        level = _level(np.array([t]), layers.get("kick", []))[0]
        if level > .01:
            _k = thump(hz("D", 1), .55) * level * .45
            s0 = int(t * SR); kicks[s0:s0 + len(_k)] += _k[: total - s0]
        t = round(t + beat * 2, 6)
    mix += kicks[:, None]
    wet = _reverb(mix, 3.6, seed=seed, damp=4000)
    out = .72 * mix + .5 * wet
    fade = int(3.0 * SR)
    out[-fade:] *= np.linspace(1, 0, fade)[:, None] ** 2
    out[: int(1.2 * SR)] *= np.linspace(0, 1, int(1.2 * SR))[:, None]
    return out / (np.abs(out).max() + 1e-9) * .5
