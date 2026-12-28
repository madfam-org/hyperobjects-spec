"""Reference audition of a resolved voice. All levels are relative to PCM full scale."""

import io
import math
import wave
from array import array

SAMPLE_RATE = 48_000
_FADE_FRAMES = SAMPLE_RATE // 100  # Last 10 ms, ending on a zero sample.


def _number(value: object, field: str, low: float, high: float) -> float:
    # Check the JSON number before conversion, including arbitrarily large integers.
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"{field} must be a number in [{low}, {high}]")
    return float(value)


def render_wav(voice: dict, velocity: float = 0.8) -> bytes:
    """Sum decaying sine modes into mono 48 kHz, signed 16-bit PCM WAV.

    T60 is the time from excitation for a mode's amplitude to fall to 0.001.
    The linear attack and final fade multiply that decay. Refuse modes at or
    beyond Nyquist and over-budget gains instead of altering the spectrum.
    """
    velocity = _number(velocity, "velocity", 0, 1)
    if not isinstance(voice, dict):
        raise ValueError("voice must be an object")
    attack_ms = _number(voice.get("attack_ms"), "attack_ms", 0.1, 50)
    modes = voice.get("modes")
    if not isinstance(modes, list) or not 1 <= len(modes) <= 32:
        raise ValueError("modes must be a list of 1 to 32 modes")

    oscillators = []
    duration = 0.0
    for index, mode in enumerate(modes):
        if not isinstance(mode, dict):
            raise ValueError(f"modes[{index}] must be an object")
        hz = _number(mode.get("hz"), f"modes[{index}].hz", 1, SAMPLE_RATE / 2)
        if hz >= SAMPLE_RATE / 2:
            raise ValueError(f"modes[{index}].hz must be below Nyquist")
        gain = _number(mode.get("gain"), f"modes[{index}].gain", 0, 1)
        if gain == 0:
            raise ValueError(f"modes[{index}].gain must be positive")
        t60 = _number(mode.get("t60_s"), f"modes[{index}].t60_s", 0.06, 8)
        duration = max(duration, t60)
        step = math.tau * hz / SAMPLE_RATE
        decay = math.log(0.001) / (t60 * SAMPLE_RATE)
        oscillators.append((gain, step, decay))
    if math.fsum(gain for gain, _, _ in oscillators) > 1:
        raise ValueError("mode gains must sum to at most 1")

    frames = math.ceil(duration * SAMPLE_RATE)
    attack_frames = attack_ms * SAMPLE_RATE / 1000
    pcm = array("h")
    for i in range(frames):
        signal = sum(
            gain * math.sin(step * i) * math.exp(decay * i) for gain, step, decay in oscillators
        )
        envelope = min(1.0, i / attack_frames, (frames - 1 - i) / _FADE_FRAMES)
        pcm.append(round(32767 * velocity * envelope * signal))

    result = io.BytesIO()
    with wave.open(result, "wb") as out:
        out.setparams((1, 2, SAMPLE_RATE, frames, "NONE", "not compressed"))
        out.writeframes(pcm)
    return result.getvalue()
