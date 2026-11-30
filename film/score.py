"""Original ambient score for the launch film, synthesized from scratch with NumPy.

Soft additive pads follow a slow D-major progression, a quiet low pulse carries the
middle of the film, and two glass chimes mark the moments the story turns on: the
staircase resolving into one edge and the logo's edge drawing across its steps.
No samples or third-party recordings are used.
"""
import numpy as np

SR = 48000
NOTE = {n: i for i, n in enumerate("C C# D D# E F F# G G# A A# B".split())}


def hz(name, octave):
    return 440.0 * 2 ** ((NOTE[name] + 12 * (octave + 1) - 69) / 12)


CHORDS = [  # (start, voicing)
    (0.0, [("D", 3), ("A", 3), ("E", 4), ("F#", 4), ("C#", 5)]),
    (8.6, [("B", 2), ("F#", 3), ("D", 4), ("A", 4), ("E", 5)]),
    (16.6, [("G", 2), ("D", 3), ("B", 3), ("F#", 4), ("A", 4)]),
    (24.4, [("A", 2), ("E", 3), ("D", 4), ("E", 4), ("B", 4)]),
    (32.2, [("D", 3), ("A", 3), ("E", 4), ("F#", 4), ("C#", 5)]),
    (39.2, [("B", 2), ("F#", 3), ("D", 4), ("A", 4), ("C#", 5)]),
    (45.6, [("G", 2), ("D", 3), ("B", 3), ("E", 4), ("A", 4)]),
    (52.5, [("D", 2), ("A", 2), ("F#", 3), ("E", 4), ("A", 4), ("D", 5)]),
]


def _envelope(n, attack, release):
    env = np.ones(n)
    a, r = int(attack * SR), int(release * SR)
    env[:a] = np.sin(np.linspace(0, np.pi / 2, a)) ** 2
    if r:
        env[-r:] *= np.cos(np.linspace(0, np.pi / 2, r)) ** 2
    return env


def _pad(freq, n, rng):
    t = np.arange(n) / SR
    out = np.zeros(n)
    for detune in (-0.0016, 0.0, 0.0019):
        f = freq * (1 + detune)
        phase = rng.uniform(0, 2 * np.pi)
        vib = 0.0009 * np.sin(2 * np.pi * rng.uniform(.08, .16) * t)
        out += np.sin(2 * np.pi * f * t * (1 + vib) + phase)
        out += 0.22 * np.sin(4 * np.pi * f * t + phase * 1.3)
        out += 0.06 * np.sin(6 * np.pi * f * t + phase * .7)
    breathe = 0.82 + 0.18 * np.sin(2 * np.pi * rng.uniform(.05, .11) * t + rng.uniform(0, 6))
    return out * breathe / 3


def _chime(freq, seconds=4.0):
    n = int(seconds * SR)
    t = np.arange(n) / SR
    partials = [(1, 1.0, 1.6), (2.0, .35, 1.1), (3.01, .16, .7), (5.43, .05, .35)]
    out = sum(a * np.exp(-t / d) * np.sin(2 * np.pi * freq * r * t) for r, a, d in partials)
    out[: int(.004 * SR)] *= np.linspace(0, 1, int(.004 * SR))
    return out


def _reverb(signal, seconds=3.2, seed=3):
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    ir = rng.standard_normal((n, 2)) * np.exp(-np.arange(n) / SR * 6.9 / seconds)[:, None]
    ir[: int(.012 * SR)] = 0
    ir /= np.sqrt((ir ** 2).sum(axis=0))
    size = 1 << int(np.ceil(np.log2(len(signal) + n)))
    out = np.stack([np.fft.irfft(np.fft.rfft(signal[:, c], size) * np.fft.rfft(ir[:, c], size), size)[: len(signal)]
                    for c in range(2)], axis=1)
    return out


def generate(duration, chimes=(), seed=7):
    rng = np.random.default_rng(seed)
    total = int(duration * SR)
    mix = np.zeros((total, 2))
    bounds = [c[0] for c in CHORDS] + [duration]
    for (start, voicing), end in zip(CHORDS, bounds[1:]):
        s0 = int(start * SR)
        tail = 2.4 if end < duration else 0.0
        n = min(total, int((end + tail) * SR)) - s0
        for i, (name, octave) in enumerate(voicing):
            tone = _pad(hz(name, octave), n, rng) * _envelope(n, 1.8 if start else 2.6, min(2.6, n / SR / 2))
            pan = (i / max(1, len(voicing) - 1)) * .6 + .2
            level = .055 if octave <= 2 else .045 if octave == 3 else .032
            mix[s0:s0 + n, 0] += tone * level * np.sqrt(1 - pan)
            mix[s0:s0 + n, 1] += tone * level * np.sqrt(pan)
    # Low pulse from the curved roof to the export, like a slow heartbeat.
    t_pulse = 16.6
    while t_pulse < 45.0:
        n = int(.9 * SR)
        s0 = int(t_pulse * SR)
        t = np.arange(n) / SR
        thump = np.sin(2 * np.pi * hz("D", 2) * t) * np.exp(-t / .22) * .07
        thump[: 480] *= np.linspace(0, 1, 480)
        mix[s0:s0 + n] += thump[:, None]
        t_pulse += 1.2
    for at, note, octave, level in chimes:
        c = _chime(hz(note, octave)) * level
        s0 = int(at * SR)
        n = min(len(c), total - s0)
        mix[s0:s0 + n, 0] += c[:n] * .9
        mix[s0:s0 + n, 1] += c[:n]
    wet = _reverb(mix)
    out = .72 * mix + .5 * wet
    fade = int(2.0 * SR)
    out[-fade:] *= np.linspace(1, 0, fade)[:, None] ** 2
    out[: int(.5 * SR)] *= np.linspace(0, 1, int(.5 * SR))[:, None]
    return out / (np.abs(out).max() + 1e-9) * .5
