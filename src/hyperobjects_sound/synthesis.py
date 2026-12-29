"""Offline reference synthesis from a single validated native graph, using the stdlib."""

from __future__ import annotations

import cmath
import io
import math
import wave
from array import array
from functools import lru_cache

from .controls import BANDS, RATE, digits, number, unpack
from .graph import compile_program


@lru_cache(maxsize=3)
def _plan(n):
    reverse = [0]*n
    for i in range(1, n):
        reverse[i] = (reverse[i >> 1] >> 1) | ((i & 1)*(n//2))
    roots = [cmath.exp(1j*math.tau*k/n) for k in range(n)]
    return reverse, roots, [(1-z.real)/12 for z in roots]


def _add_frame(channel, positive, start):
    """Real unscaled inverse FFT. Center phase, undo amplitude calibration, overlap-add."""
    n = 2*len(positive)
    reverse, roots, window = _plan(n)
    bins = [0j]*n
    for k in range(1, n//2):
        z = -positive[k] if k % 2 else positive[k]
        bins[reverse[k]] = z
        bins[reverse[n-k]] = z.conjugate()
    half = 1
    while half < n:
        step = n//(2*half)
        for block in range(0, n, 2*half):
            k = 0
            for i in range(block, block+half):
                j = i+half
                v = bins[j]*roots[k]
                bins[j] = bins[i]-v
                bins[i] += v
                k += step
        half *= 2
    for i in range(max(0, -start), min(n, len(channel)-start)):
        channel[i+start] += bins[i].real*window[i]


def _lobe(d):
    if d == 0:
        return 1.0
    if abs(1-d*d) <= 1e-10:
        return 0.5
    return math.sin(math.pi*d)/(math.pi*d*(1-d*d))


def _resonance(program, hz, t):
    bias = 0
    for mode in program["model"]["modes"]:
        center = program["reference_hz"]*mode["ratio"]
        distance = (hz-center)/max(22, .015*center)
        strength = mode["gain"]*10**(-3*t/mode["t60_s"])
        bias = max(bias, strength/(1+distance**2))
    return 1+bias


def _oscillators(program, name, channels):
    layer = program[name]
    n = layer.get("window", 128)
    if name == "attacks":
        rows = ((number(digits(row[:3]), 0), row[3:]) for row in layer["events"])
    else:
        rows = enumerate(layer["rows"])
    for frame, row in rows:
        if not row:
            continue
        t = max(0, (frame-1)*n/(4*RATE))
        bins = [[0j]*(n//2) for _ in channels]
        for hz, values in unpack(row, len(channels)):
            at = hz*n/RATE
            center = math.floor(at+.5)
            color = _resonance(program, hz, t) if name == "steady" else 1
            lobes = [(k, color*_lobe(k-at)) for k in range(center-5, center+6)
                     if 0 < abs(k) < n//2]
            for band, (db, phase) in zip(bins, values, strict=True):
                if db is not None:
                    amplitude = cmath.rect(10**(db/20), math.tau*phase)
                    for k, weight in lobes:
                        band[abs(k)] += weight*(amplitude if k > 0 else amplitude.conjugate())
        for channel, band in zip(channels, bins, strict=True):
            _add_frame(channel, band, (frame-3)*n//4)


def _random(seed):
    while True:
        seed ^= (seed << 13) & 0xffffffff
        seed ^= seed >> 17
        seed ^= (seed << 5) & 0xffffffff
        yield seed/2**32


def _texture(layer, channels):
    random = _random(layer["seed"])
    amplitudes = [1.45*10**(-1.5*k/20) for k in range(63)] + [0.]
    for frame, row in enumerate(layer["rows"]):
        data = digits(row)
        bins = [[0j]*512 for _ in channels]
        for i, (first, end) in enumerate(zip(BANDS, BANDS[1:], strict=False)):
            if len(channels) == 2:
                corr = (data[96+i]-31)/31
                side = math.sqrt(1-corr*corr)
            for k in range(first, end):
                z = cmath.exp(1j*math.tau*next(random))
                bins[0][k] = amplitudes[data[i]]*z
                if len(channels) == 2:
                    rotation = complex(corr, side if next(random) >= .5 else -side)
                    bins[1][k] = amplitudes[data[48+i]]*z*rotation
        for channel, band in zip(channels, bins, strict=True):
            _add_frame(channel, band, (frame-3)*256)


def _balance(layers, program):
    """Match the untrimmed sum to the contour. Trims remain independently audible."""
    length = program["motion"]["samples"]
    levels = digits(program["motion"]["levels"])
    gains = [10**(program[key]["gain_db"]/20) for key in layers]
    channels = list(zip(*layers.values(), strict=True))
    output = [array("d", [0])*length for _ in channels]
    knots = []
    for start in range(0, length, 32):
        end = min(start+32, length)
        power = 0.
        for dest, (a, b, c, d) in zip(output, channels, strict=True):
            for i in range(start, end):
                power += (a[i]+b[i]+c[i]+d[i])**2
                dest[i] = gains[0]*a[i]+gains[1]*b[i]+gains[2]*c[i]+gains[3]*d[i]
        center = (start+end)/2
        rms = math.sqrt(power/((end-start)*len(channels)))
        attack = min(1, center*1000/(RATE*program["model"]["attack_ms"]))
        j = 2*(start//32)
        q = 64*levels[j]+levels[j+1]
        target = 0 if q == 511 else 10**(-q/80)*(.3+.7*attack)
        knots.append((center, min(8., target/(rms+1e-11))))
    knots = [(0, knots[0][1]), *knots, (length, knots[-1][1])]
    for (t, g), (u, h) in zip(knots, knots[1:], strict=False):
        for i in range(math.ceil(t), math.ceil(u)):
            gain = g+(h-g)*(i-t)/(u-t)
            for dest in output:
                dest[i] *= gain
    return output


def synthesize(graph: dict) -> list[array]:
    """Render at the graph's reference frequency, with common stereo monitor gain."""
    program = compile_program(graph)
    if "motion" not in program:
        raise ValueError("expected an independent resynthesize output")
    motion = program["motion"]
    n, count = motion["samples"], motion["channels"]
    layers = {key: [array("d", [0])*n for _ in range(count)]
              for key in ("steady", "detail", "attacks", "texture")}
    for key in ("steady", "detail", "attacks"):
        _oscillators(program, key, layers[key])
    _texture(program["texture"], layers["texture"])
    output = _balance(layers, program)
    peak = max(abs(v) for channel in output for v in channel)
    rms = math.sqrt(sum(v*v for channel in output for v in channel)/(count*n))
    if peak < 1e-7:
        raise ValueError("silent synthesis")
    gain = min(.125/peak, .025/rms)
    for channel in output:
        for i in range(n):
            edge = min(1, i/22, (n-1-i)/221)
            channel[i] *= gain*(1-math.cos(math.pi*edge))/2
    return output


def audition(graph: dict) -> bytes:
    """Return interleaved signed 24-bit PCM WAV. No I/O or source material."""
    channels = synthesize(graph)
    pcm = bytearray()
    for frame in zip(*channels, strict=True):
        for value in frame:
            pcm.extend(round(value*8388607).to_bytes(3, "little", signed=True))
    result = io.BytesIO()
    with wave.open(result, "wb") as out:
        out.setparams((len(channels), 3, RATE, len(channels[0]), "NONE", "not compressed"))
        out.writeframes(pcm)
    return result.getvalue()
