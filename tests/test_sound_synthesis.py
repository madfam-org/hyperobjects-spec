"""Offline synthesis and validation fixtures, using only mathematical controls."""

import io
import json
import math
import wave
from copy import deepcopy

import pytest

from hyperobjects_sound.cli import main
from hyperobjects_sound.controls import DIGITS, unpack
from hyperobjects_sound.graph import compile_graph, compile_program
from hyperobjects_sound.synthesis import audition, synthesize


def code(value, width=3):
    return "".join(chr(DIGITS[(value >> (6*i)) & 63]) for i in reversed(range(width)))


def tone(window, samples, f=440):
    rows = []
    for frame in range((samples*4+window-1)//window+3):
        phase = round(512*f*(frame-1)*window/(4*44100)) % 512
        rows.append(code(10*f)+code(40*512+phase)+code(40*512+(phase+256) % 512))
    return rows


@pytest.fixture
def graph():
    n = 4411  # Include an incomplete last level block.
    return {
        "version": "1.2.0", "kernel": "sound", "units": "mm", "outputs": {"voice": "mix"},
        "nodes": [
            {"id": "input", "type": "drive"},
            {"id": "hit", "type": "excite", "inputs": {"drive": "input"}},
            {"id": "parts", "type": "partials",
             "params": {"modes": [{"ratio": 1, "gain": .9, "t60_s": .4}]}},
            {"id": "body", "type": "resonate",
             "inputs": {"excitation": "hit", "modes": "parts"}},
            {"id": "env", "type": "envelope", "inputs": {"spectrum": "body"},
             "params": {"attack_ms": 3}},
            {"id": "long", "type": "sinusoids",
             "params": {"window": 2048, "gain_db": 0, "rows": tone(2048, n)}},
            {"id": "short", "type": "sinusoids",
             "params": {"window": 512, "gain_db": 0, "rows": [""]*((n+127)//128+3)}},
            {"id": "air", "type": "noise_bands",
             "params": {"seed": 1, "gain_db": 0, "rows": ["_"*96+"V"*48]*((n+255)//256+3)}},
            {"id": "hits", "type": "transients", "params": {"gain_db": 0, "events": []}},
            {"id": "shape", "type": "contour",
             "params": {"channels": 2, "samples": n, "levels": code(52, 2)*((n+31)//32)}},
            {"id": "mix", "type": "resynthesize", "params": {"reference_hz": 440},
             "inputs": {"model": "env", "steady": "long", "detail": "short",
                        "texture": "air", "attacks": "hits", "motion": "shape"}},
        ],
    }


def params(graph, node_id):
    return next(n["params"] for n in graph["nodes"] if n["id"] == node_id)


def test_independent_stereo_and_control_units(graph):
    program = compile_program(graph)
    assert program["model"] == compile_graph(graph)
    assert list(unpack(program["steady"]["rows"][1], 2)) == [(440, [(-10, 0), (-10, .5)])]
    left, right = synthesize(graph)
    assert len(left) == len(right) == 4411
    assert all(channel[0] == channel[-1] == 0 for channel in (left, right))
    assert 0 < max(map(abs, left)) <= .125
    assert max(abs(x+y) for x, y in zip(left, right, strict=True)) < 1e-12
    crossings = sum(left[i-1] < 0 <= left[i] for i in range(1, len(left)))
    assert 43 <= crossings <= 45
    assert math.sqrt(sum(x*x for x in left)/len(left)) <= .025
    graph["nodes"].reverse()
    graph["meta"] = {"ignored": "metadata carries no synthesis inputs"}
    assert synthesize(graph) == [left, right]


def test_render_is_driven_by_connected_parameters(graph):
    n = params(graph, "shape")["samples"]
    params(graph, "short")["rows"] = tone(512, n, 710)
    params(graph, "hits")["events"] = [code(10)+tone(128, n, 1800)[10]]
    rows = params(graph, "air")["rows"]
    rows[:] = ["J"*96+"V"*48]*len(rows)
    baseline = audition(graph)
    for node, key, new in (("mix", "reference_hz", 220), ("air", "seed", 342),
                           ("long", "gain_db", -24), ("short", "gain_db", -48),
                           ("hits", "gain_db", -30), ("env", "attack_ms", 50),
                           ("air", "gain_db", -12)):
        changed = deepcopy(graph)
        params(changed, node)[key] = new
        assert audition(changed) != baseline
    assert audition(graph) == baseline


@pytest.mark.parametrize(("node", "key", "bad"), [
    ("mix", "reference_hz", 0), ("air", "seed", 0), ("air", "seed", 2**32),
    ("short", "window", 2048), ("long", "gain_db", float("nan")),
    ("long", "gain_db", True), ("short", "rows", []),
    ("shape", "samples", 176401), ("shape", "channels", 3),
    ("shape", "levels", "0"), ("shape", "levels", "__"*138),
    ("hits", "events", ["000"]), ("hits", "events", [code(144)+code(4400)+"0"*6]),
    ("hits", "events", ["000"+code(4400)+"0"*6]*2),
    ("env", "attack_ms", -1), ("parts", "modes", [None]),
    ("air", "url", "no external inputs"),
])
def test_reject_invalid_program_before_render(graph, node, key, bad):
    params(graph, node)[key] = bad
    with pytest.raises(ValueError):
        compile_program(graph)


@pytest.mark.parametrize(("node", "bad"), [
    ("long", "0"), ("long", "00!"*3), ("long", "0"*9), ("long", "_"*9),
    ("short", (code(4400)+"0"*6)*21), ("air", "_"*144), ("air", "0"*48),
])
def test_reject_bad_fields(graph, node, bad):
    params(graph, node)["rows"][0] = bad
    with pytest.raises(ValueError):
        compile_graph(graph)


def test_cli_needs_only_one_graph_and_never_overwrites(graph, tmp_path):
    path = tmp_path/"sound.graph.json"
    path.write_text(json.dumps(graph))
    out = tmp_path/"stereo.wav"
    args = ["audition", str(path), "--out", str(out)]
    assert main(args) == 0
    wav = out.read_bytes()
    with wave.open(io.BytesIO(wav)) as reader:
        assert reader.getparams()[:4] == (2, 3, 44100, 4411)
    assert main(args) != 0
    assert out.read_bytes() == wav
