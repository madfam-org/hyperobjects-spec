"""Allocation of local workings must not depend on the order of commutative factors."""

import pytest

pytest.importorskip("numpy")

from graph_convert.sheet import emit, terms
from graph_convert.sheet.terms import Term, add, fn, num, var


def _pair(op, left, right):
    # Represent both possible traversal orders, including the hash-dependent one.
    entries = ((left, 1), (right, 1))
    return Term(op, (0.0, entries) if op == "sum" else (entries,))


def _tables():
    index = var("s")
    a = Term("pick", (index, num(3), num(4)))
    b = Term("pick", (fn("mod", index, num(2)), num(-1), num(1)))
    return a, b


def _evaluate(group, turn):
    env = {"s": turn}
    for i, field in enumerate(group.get("work", ()), 1):
        env[f"w{i}"] = terms.evaluate(field, env)
    return terms.evaluate(group["point"], env)


@pytest.mark.parametrize("op", ["sum", "product"])
def test_bound_tables_keep_their_numbers_if_the_sum_or_product_is_walked_backwards(op):
    first, second = _tables()
    left, right = _pair(op, first, second), _pair(op, second, first)
    forward, reverse = [emit.Emit(None).tabled({"point": t}, ()) for t in (left, right)]
    for s in (0, 1):
        assert _evaluate(forward, s) == _evaluate(reverse, s) == terms.evaluate(left, {"s": s})
    assert len(forward["work"]) == 2
    assert forward == reverse


def test_nested_picks_read_only_earlier_workings_and_reuse_a_shared_table():
    first, second = _tables()
    inside = Term("pick", (var("s"), first, second))
    group = emit.Emit(None).tabled({"point": add(inside, first)}, ())
    assert len(group["work"]) == 3
    assert [_evaluate(group, i) for i in (0, 1)] == [6, 5]


def test_direct_and_parameter_only_tables_keep_their_existing_scope():
    direct, _ = _tables()
    by_option = Term("pick", (var("option"), num(2), num(3)))
    entry = {"a": direct, "b": add(by_option, num(1)), "count": direct}
    assert emit.Emit(None).tabled(entry, ("count",)) == entry


def test_equally_useful_formula_parts_have_a_stable_winner():
    first = fn("sqrt", add(var("alpha"), var("beta")))
    second = fn("sqrt", add(var("delta"), var("gamma")))
    choices = [emit._largest(_pair("sum", a, b)) for a, b in ((first, second), (second, first))]
    assert choices[0] in (first, second)
    assert choices[0] == choices[1]
