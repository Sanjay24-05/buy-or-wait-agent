from datetime import date, timedelta

import pytest

from buyorwait.changes import apply_changes, candidates, plans_with_changes, ranked_combos, render
from buyorwait.data import Request
from buyorwait.forecast import Change, ForecastConfig, UserContext
from buyorwait.fx import RateTable
from buyorwait.plans import decide
from buyorwait.streams import detect
from tests.helpers import monthly, profile

RD = date(2025, 6, 1)
CFG = ForecastConfig()


def _ctx(events, **pkw) -> UserContext:
    fx = RateTable([])
    s, v = detect(events, "INR", RD, fx)
    return UserContext(profile(**pkw), events, s, v, fx, {}, RD, "max3")


def _subs():
    backup = monthly(date(2025, 1, 12), 5, 11.0, category="cloud_storage", flexibility="stoppable",
                     description="Online backup")
    stream = monthly(date(2025, 1, 9), 5, 47.0, category="streaming", min_allowed=23.5,
                     flexibility="reducible_or_stoppable", description="Streaming")
    rent = monthly(date(2025, 1, 2), 5, 500.0, category="rent", description="Rent")
    return backup, stream, rent


def test_candidates_respect_flexibility_and_lists() -> None:
    backup, stream, rent = _subs()
    ctx = _ctx(backup + stream + rent, stop_ok=("cloud_storage", "streaming"), reduce_ok=("streaming",))
    alts = {tuple(render(c) for c in a) for a in candidates(ctx)}
    assert alts == {(f"stop:{backup[-1].event_id}",),
                    (f"reduce_to:{stream[-1].event_id}:23.50", f"stop:{stream[-1].event_id}")}


def test_protected_category_excluded() -> None:
    backup, stream, _ = _subs()
    ctx = _ctx(backup + stream, stop_ok=("cloud_storage", "streaming"), protect=("streaming",))
    assert [[c.event_id for c in a] for a in candidates(ctx)] == [[backup[-1].event_id]]


def test_stop_and_reduce_change_forecast() -> None:
    _, stream, _ = _subs()
    ctx = _ctx(stream, stop_ok=("streaming",), reduce_ok=("streaming",))
    (red, stop), = candidates(ctx)
    assert apply_changes(ctx, [stop]).streams[0].amount == 0.0
    assert apply_changes(ctx, [red]).streams[0].amount == 23.5


@pytest.mark.parametrize("order,expected", [
    ("fewest_first", ["stop:S"]),
    ("least_cut_first", ["reduce_to:S:23.50", "stop:B"]),
])
def test_orderings(order: str, expected: list[str]) -> None:
    backup, stream, _ = _subs()
    ctx = _ctx(backup + stream, stop_ok=("cloud_storage", "streaming"), reduce_ok=("streaming",))
    req = Request("r", "u1", RD, "other", 100.0, "100", RD + timedelta(days=10), False, "")
    # shortfall of ~31/month over three months: needs >= 93 of cut over the 90 days
    ok = lambda combo: sum((11 if c.action == "stop" and c.event_id == backup[-1].event_id else
                            47 if c.action == "stop" else 23.5) for c in combo) * 3 >= 93
    first = next(cb for cb in ranked_combos(ctx, req, CFG, order) if ok(cb))
    names = {backup[-1].event_id: "B", stream[-1].event_id: "S"}
    got = sorted(render(Change(c.action, names[c.event_id], c.new_amount, c.stream_id)) for c in first)
    assert got == sorted(expected)


def test_never_more_than_three_or_same_item_twice() -> None:
    evs = []
    for i, cat in enumerate(("a", "b", "c", "d")):
        evs += monthly(date(2025, 1, 5 + i), 5, 10.0, category=cat, flexibility="reducible_or_stoppable",
                       min_allowed=5.0, description=cat)
    ctx = _ctx(evs, stop_ok="abcd", reduce_ok="abcd")
    req = Request("r", "u1", RD, "other", 1.0, "1", RD, False, "")
    for combo in ranked_combos(ctx, req, CFG):
        assert len(combo) <= 3 and len({c.event_id for c in combo}) == len(combo)


def test_decide_uses_changes_only_when_needed() -> None:
    backup, stream, _ = _subs()
    p = dict(stop_ok=("cloud_storage", "streaming"), reduce_ok=("streaming",))
    need = Request("r", "u1", RD, "other", 850.0, "850", RD + timedelta(days=5), False, "")
    d = decide(_ctx(backup + stream, balance=1000.0, min_balance=0.0, **p), need, [], CFG)
    assert d.status == "affordable_with_plan" and d.method == "full_payment" and d.changes
    easy = Request("r", "u1", RD, "other", 100.0, "100", RD + timedelta(days=5), False, "")
    assert decide(_ctx(backup + stream, balance=1000.0, min_balance=0.0, **p), easy, [], CFG).changes == ()
    assert plans_with_changes(_ctx(backup + stream, balance=10.0, **p), need, [], CFG) == []


def test_history_edit_limited_to_flexible_permitted_rows() -> None:
    _, stream, _ = _subs()
    fixed_twin = monthly(date(2025, 1, 9), 5, 47.0, category="streaming", description="Streaming")
    ctx = _ctx(stream + fixed_twin, stop_ok=("streaming",))
    stop = Change("stop", stream[-1].event_id, None, "item:streaming:Streaming")
    edited = apply_changes(ctx, [stop]).events
    assert all(e.amount == 47.0 for e in edited if e.flexibility == "fixed")
    assert all(e.amount == 0.0 for e in edited if e.flexibility != "fixed")
    not_permitted = apply_changes(_ctx(stream), [stop]).events  # streaming not in stop_ok
    assert all(e.amount == 47.0 for e in not_permitted)


def test_default_order_is_least_cut_first() -> None:
    import buyorwait.changes as ch
    assert ch.ORDER == "least_cut_first"
