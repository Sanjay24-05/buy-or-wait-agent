from datetime import date, timedelta

from buyorwait.data import Option, Request
from buyorwait.forecast import ForecastConfig, UserContext
from buyorwait.fx import RateTable
from buyorwait.plans import decide
from tests.helpers import ev, profile

RD = date(2025, 6, 1)
CFG = ForecastConfig()


def _req(amount: float, due_days: int = 30, partial: bool = True) -> Request:
    return Request("r1", "u1", RD, "purchase", amount, str(amount), RD + timedelta(days=due_days), partial, "")


def _opt(oid: str, n: int, amt: float, total: float, first_days: int = 0, freq: int = 30) -> Option:
    return Option(oid, "r1", "installments", amt, str(amt), n, RD + timedelta(days=first_days), freq,
                  total - amt * n, total)


def _ctx(balance: float, min_balance: float = 200.0, salary_day: int | None = None, salary: float = 0,
         **pkw) -> UserContext:
    evs = []
    if salary_day is not None:
        evs.append(ev(RD, salary, "salary", "credit", status="scheduled",
                      settle=RD + timedelta(days=salary_day)))
    return UserContext(profile(balance, min_balance, **pkw), evs, [], [], RateTable([]))


def test_affordable_now() -> None:
    d = decide(_ctx(1000), _req(500), [], CFG)
    assert (d.status, d.method, d.earliest, d.amount_safe) == ("affordable_now", "full_payment", RD, 500)
    assert d.plan.payments == ((RD, 500),)


def test_installments_when_full_not_accepted_but_safe() -> None:
    d = decide(_ctx(1000, methods=("installments",), max_inst=3), _req(600, due_days=90),
               [_opt("o1", 3, 210, 630)], CFG)
    assert (d.status, d.method, d.earliest) == ("affordable_with_plan", "installments", RD)


def test_cheaper_installment_wins() -> None:
    opts = [_opt("o2", 3, 220, 660), _opt("o1", 3, 210, 630)]
    d = decide(_ctx(1000, methods=("installments",), max_inst=6), _req(600, due_days=90), opts, CFG)
    assert d.plan.option_id == "o1"


def test_installment_tie_lowest_id() -> None:
    opts = [_opt("o9", 3, 210, 630), _opt("o3", 3, 210, 630)]
    d = decide(_ctx(1000, methods=("installments",), max_inst=6), _req(600, due_days=90), opts, CFG)
    assert d.plan.option_id == "o3"


def test_partial_payment_two_payments() -> None:
    d = decide(_ctx(500, salary_day=10, salary=1000, methods=("partial_payment",)), _req(600), [], CFG)
    assert d.method == "partial_payment" and d.status == "affordable_with_plan"
    assert d.plan.payments == ((RD, 300.0), (RD + timedelta(days=10), 300.0))
    assert d.earliest == RD + timedelta(days=10)


def test_partial_rejected_when_not_allowed_or_late() -> None:
    ctx = _ctx(500, salary_day=10, salary=1000, methods=("partial_payment",))
    assert decide(ctx, _req(600, partial=False), [], CFG).method == "not_recommended"
    assert decide(ctx, _req(600, due_days=5), [], CFG).method == "not_recommended"


def test_wait_needs_full_payment_accepted() -> None:
    d = decide(_ctx(500, salary_day=10, salary=1000), _req(600), [], CFG)
    assert (d.method, d.status, d.plan.payments) == ("wait", "affordable_later",
                                                      ((RD + timedelta(days=10), 600),))
    d2 = decide(_ctx(500, salary_day=10, salary=1000, methods=("installments",), max_inst=3),
                _req(600), [], CFG)
    assert (d2.method, d2.status) == ("not_recommended", "affordable_later")


def test_installment_ending_after_due_rejected() -> None:
    ctx = _ctx(5000, methods=("installments",), max_inst=7)
    d = decide(ctx, _req(600, due_days=100), [_opt("o1", 6, 110, 660)], CFG)  # last payment day 150
    assert d.method == "not_recommended" and d.status == "affordable_later" and d.earliest == RD


def test_installment_count_over_max_rejected() -> None:
    d = decide(_ctx(5000, methods=("installments",), max_inst=2), _req(600, due_days=200),
               [_opt("o1", 3, 210, 630)], CFG)
    assert d.method == "not_recommended"


def test_not_affordable() -> None:
    d = decide(_ctx(300), _req(600), [], CFG)
    assert (d.method, d.status, d.earliest, d.amount_safe) == ("not_recommended", "not_affordable", None, 100)
