"""Audition tests read the actual WAV, without an audio device or DSP dependency."""

import io
import math
import struct
import wave

import pytest

from hyperobjects_sound.render import render_wav

RATE = 48_000
MODE = {"hz": 440, "gain": 1, "t60_s": 1}
VOICE = {"attack_ms": 5, "modes": [MODE]}


def samples(data: bytes) -> tuple[int, ...]:
    with wave.open(io.BytesIO(data), "rb") as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, RATE)
        count = wav.getnframes()
        return struct.unpack(f"<{count}h", wav.readframes(count))


def test_frequency_and_format():
    data = render_wav(VOICE)
    assert data == render_wav(VOICE, velocity=0.8)
    pcm = samples(data)
    assert len(pcm) == RATE
    assert pcm[0] == pcm[-1] == 0
    crossings = [i for i in range(1, RATE) if pcm[i - 1] <= 0 < pcm[i]]
    assert len(crossings) == 440
    assert (len(crossings) - 1) * RATE / (crossings[-1] - crossings[0]) == pytest.approx(
        440, abs=0.05
    )


def test_linear_attack_exponential_decay_and_fade():
    # At 250 Hz, the positive peaks of sin() are at 1, 5, 9, ... ms.
    pcm = samples(render_wav({"attack_ms": 5, "modes": [dict(MODE, hz=250)]}, velocity=1))
    for ms, envelope in [(1, 0.2), (5, 1), (105, 1), (505, 1), (993, (7 * 48 - 1) / 480)]:
        expected = 32767 * envelope * 10 ** (-3 * ms / 1000)
        assert pcm[ms * 48] == pytest.approx(expected, abs=0.5)


def test_modes_keep_independent_gains_and_decay_at_their_own_rates():
    a = dict(MODE, hz=330, gain=0.75, t60_s=0.06)
    b = dict(MODE, hz=660, gain=0.25, t60_s=0.12101)
    voice = {"attack_ms": 0.1, "modes": [a, b]}
    pcm = samples(render_wav(voice, velocity=1))
    assert len(pcm) == math.ceil(b["t60_s"] * RATE)
    assert 0 < max(map(abs, pcm)) < 32767
    for i in [11, 57, 2500, 4201]:
        t = i / RATE
        expected = 32767 * sum(
            m["gain"] * math.sin(math.tau * m["hz"] * t) * 10 ** (-3 * t / m["t60_s"])
            for m in [a, b]
        )
        assert pcm[i] == pytest.approx(expected, abs=0.5)
    assert not any(samples(render_wav(voice, velocity=0)))
    soft = samples(render_wav(voice, velocity=0.5))
    assert max(abs(2 * x - y) for x, y in zip(soft, pcm, strict=True)) <= 1


@pytest.mark.parametrize("velocity", [-0.01, 1.01, True, math.nan, math.inf, "1"])
def test_invalid_velocity(velocity):
    with pytest.raises(ValueError, match="velocity"):
        render_wav(VOICE, velocity)


@pytest.mark.parametrize(
    "voice",
    [
        None,
        {},
        {"attack_ms": 1},
        dict(VOICE, attack_ms=0.09),
        dict(VOICE, attack_ms=50.1),
        dict(VOICE, attack_ms=math.nan),
        dict(VOICE, modes=[]),
        dict(VOICE, modes=[None]),
        dict(VOICE, modes=[{}]),
        dict(VOICE, modes=[dict(MODE, gain=0.01)] * 33),
        dict(VOICE, modes=[MODE, dict(MODE, gain=0.01)]),
    ],
)
def test_malformed_or_over_budget_voice(voice):
    with pytest.raises(ValueError):
        render_wav(voice)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("hz", 0.999),
        ("hz", 24_000),
        ("hz", 24_001),
        ("hz", math.inf),
        ("hz", 10**500),
        ("gain", 0),
        ("gain", -0.01),
        ("gain", math.nan),
        ("gain", True),
        ("t60_s", 0.059),
        ("t60_s", 8.1),
        ("t60_s", -math.inf),
    ],
)
def test_invalid_mode_values(field, value):
    with pytest.raises(ValueError, match=field):
        render_wav(dict(VOICE, modes=[{**MODE, field: value}]))
