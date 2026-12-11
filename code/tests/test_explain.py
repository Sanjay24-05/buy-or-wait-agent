import re
from datetime import date

from buyorwait.data import Dataset
from buyorwait.explain import explain, long_date, money
from buyorwait.forecast import ForecastConfig, build_context
from buyorwait.pipeline import run
from buyorwait.plans import decide
from buyorwait.validator import check_row


def test_money_and_dates() -> None:
    assert money("IDR", 15952906.67) == "IDR 15,952,906.67"
    assert money("EUR", 620.4) == "EUR 620.40"
    assert money("ZAR", 18000.0) == "ZAR 18,000"
    assert long_date(date(2025, 8, 8)) == "8 August 2025"


def test_templates_match_gold_wording(sds: Dataset) -> None:
    """Build the gold decision for each method and compare wording exactly."""
    from buyorwait.forecast import Change
    from buyorwait.plans import Decision, Plan
    cases = {
        "request_01": ("full_payment", ((date(2024, 3, 3), 25256.0),), ()),
        "request_02": ("installments", ((date(2025, 8, 8), 15952906.67),) * 3, ()),
        "request_03": ("wait", ((date(2019, 11, 15), 5491000.0),), ()),
        "request_19": ("partial_payment", ((date(2024, 9, 4), 28820.0), (date(2024, 9, 15), 10840.0)), ()),
        "request_21": ("full_payment", ((date(2026, 4, 3), 1574.4),),
                       (Change("stop", "event_1815", None, "x"), Change("reduce_to", "event_1816", 23.5, "y"))),
        "request_05": (None, (), ()),
        "request_14": (None, (), ()),
    }
    for rid, (method, pays, changes) in cases.items():
        req = next(r for r in sds.requests if r.request_id == rid)
        gold = next(s for s in sds.samples if s["request_id"] == rid)
        ctx = build_context(sds, req, ForecastConfig())
        plan = Plan(method, pays, None, changes, req.amount) if method else None
        d = Decision(float(gold["amount_safe_to_pay"]), gold["affordability_status"],
                     method or "not_recommended", plan, None, changes)
        assert explain(d, req, ctx) == gold["decision_explanation"], rid


def test_explanation_numbers_are_grounded(sds: Dataset) -> None:
    cfg = ForecastConfig()
    for req in sds.requests:
        ctx = build_context(sds, req, cfg)
        d = decide(ctx, req, sds.options.get(req.request_id, []), cfg)
        text = explain(d, req, ctx)
        allowed = {req.amount, d.amount_safe, ctx.profile.min_balance}
        allowed |= {a for _, a in (d.plan.payments if d.plan else ())}
        allowed |= {c.new_amount for c in d.changes if c.new_amount}
        for tok in re.findall(r"[A-Z]{3} ([\d,]+(?:\.\d+)?)", text):
            assert any(abs(float(tok.replace(",", "")) - a) < 0.006 for a in allowed), (req.request_id, tok)


def test_eval_run_is_complete_and_valid(ds: Dataset) -> None:
    rows = run(ds, ForecastConfig())
    assert [r.request_id for r in rows] == [r.request_id for r in ds.requests]
    for row, req in zip(rows, ds.requests):
        assert check_row(row, req, ds.profiles[req.user_id], ds.options.get(req.request_id, []),
                         ds.events.get(req.user_id, [])) == []
