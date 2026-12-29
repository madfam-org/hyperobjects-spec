"""Control fields for the sound pack's independent sinusoidal/noise model."""

from __future__ import annotations

RATE = 44_100
BANDS = (*range(1, 27), 29, 33, 38, 43, 49, 56, 64, 73, 83, 95, 108, 123, 140,
         159, 181, 206, 235, 267, 304, 347, 395, 450, 512)
DIGITS = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-_"
_VALUES = bytes(DIGITS.find(i) % 256 for i in range(256))


def digits(row: str) -> bytes:
    if not isinstance(row, str) or not row.isascii():
        raise ValueError("expected an ASCII control row")
    data = row.encode().translate(_VALUES)
    if 255 in data:
        raise ValueError("invalid control digit")
    return data


def number(data: bytes, i: int) -> int:
    return (data[i] << 12) | (data[i+1] << 6) | data[i+2]


def unpack(row: str, channels: int):
    """Yield Hz and per-channel (dB, cycles) pairs. A mute has level None."""
    data = digits(row)
    stride = 3 + channels * 3
    if channels not in (1, 2) or len(data) % stride:
        raise ValueError("incomplete oscillator")
    for i in range(0, len(data), stride):
        values = []
        for j in range(i+3, i+stride, 3):
            level, phase = divmod(number(data, j), 512)
            values.append((None if level == 511 else -level/4, phase/512))
        yield number(data, i)/10, values


def check_controls(inputs: dict, reference: float) -> None:
    """Cross-check the linked layers, including every field, before any synthesis."""
    if inputs["model"]["excitation"]["kind"] != "excite":
        raise ValueError("resynthesis requires a frequency probe")
    model = inputs["model"]
    attack = model["attack_ms"]
    if type(attack) not in (int, float) or not .1 <= attack <= 50:
        raise ValueError("invalid attack_ms")
    previous = 0
    for mode in model["modes"]:
        if not isinstance(mode, dict) or mode.keys() != {"ratio", "gain", "t60_s"} or any(
            type(v) not in (int, float) for v in mode.values()
        ):
            raise ValueError("invalid resonator")
        if not (previous < mode["ratio"] <= 128 and (previous or mode["ratio"] == 1)
                and 0 < mode["gain"] <= 1 and .06 <= mode["t60_s"] <= 8):
            raise ValueError("invalid resonator parameters")
        previous = mode["ratio"]
    if type(reference) not in (float, int) or not 1 <= reference <= 20_000:
        raise ValueError("invalid reference_hz")
    motion = inputs["motion"]
    length, channels = motion["samples"], motion["channels"]
    if type(channels) is not int or channels not in (1, 2):
        raise ValueError("expected one or two channels")
    if type(length) is not int or not 64 <= length <= 4*RATE:
        raise ValueError("expected 64 samples to four seconds")
    levels = digits(motion["levels"])
    if len(levels) != 2*((length+31)//32) or max(levels[::2]) > 7:
        raise ValueError("invalid contour levels")
    for name, window, limit in (("steady", 2048, 40), ("detail", 512, 20),
                                ("attacks", 128, 7), ("texture", 1024, 0)):
        part = inputs[name]
        gain = part["gain_db"]
        if type(gain) not in (int, float) or not -96 <= gain <= 12:
            raise ValueError("gain_db must lie between -96 and 12")
        hop = window // 4
        frames = (length+hop-1)//hop + 3
        sparse = name == "attacks"
        rows = part["events" if sparse else "rows"]
        if not isinstance(rows, list) or (len(rows) > frames if sparse else len(rows) != frames):
            raise ValueError(f"{name}: wrong frame count")
        if not limit:
            if type(part["seed"]) is not int or not 1 <= part["seed"] < 2**32:
                raise ValueError("expected a nonzero 32-bit seed")
            for row in rows:
                data = digits(row)
                if len(data) != (48 if channels == 1 else 144) or 63 in data[96:]:
                    raise ValueError("invalid noise levels or coherence")
            continue
        if not sparse and (type(part["window"]) is not int or part["window"] != window):
            raise ValueError(f"{name}: expected a {window}-sample window")
        stride = 3 + channels*3
        last = -1
        for row in rows:
            data = digits(row)
            if sparse:
                if len(data) <= 3 or not last < number(data, 0) < frames:
                    raise ValueError("transients must be nonempty, ordered and in range")
                last = number(data, 0)
                data = data[3:]
            if len(data) % stride or len(data) > limit*stride:
                raise ValueError(f"{name}: incomplete or excessive oscillators")
            for i in range(0, len(data), stride):
                if not 100 <= number(data, i) <= 220_000:
                    raise ValueError("oscillator must be between 10 and 22000 Hz")
