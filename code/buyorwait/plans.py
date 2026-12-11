"""Candidate plans, eligibility and ranking (design D5)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Literal, Sequence

from .data import Option, Request
from .forecast import (HORIZON, Change, ForecastConfig, UserContext, build_flows, earliest_full,
                       payments_safe, safe_amount, series)
from .validator import option_schedule

if TYPE_CHECKING:
    from .evidence.schemas import Amendment

Method = Literal["full_payment", "partial_payment", "installments", "wait"]


@dataclass(frozen=True)
class Plan:
    method: Method
    payments: tuple[tuple[date, float], ...]
    option_id: str | None
    changes: tuple[Change, ...]
    total: float

    def rank_key(self) -> tuple:
        return (bool(self.changes), round(self.total, 2), self.payments[0][0], len(self.payments),
                self.option_id or "")


@dataclass(frozen=True)
class Decision:
    amount_safe: float
    status: str
    method: str
    plan: Plan | None
    earliest: date | None
    changes: tuple[Change, ...]


@dataclass(frozen=True)
class Forecast:
    ser: list[tuple[date, float]]
    safe: float
    earliest: date | None


def forecast(ctx: UserContext, req: Request, cfg: ForecastConfig,
             amendments: Sequence["Amendment"] = (), changes: Sequence[Change] = ()) -> Forecast:
    days = HORIZON * 2 if cfg.window == "rolling" else HORIZON
    flows = build_flows(ctx, req.request_date, days, cfg, amendments, changes)
    ser = series(ctx.profile.balance, flows, req.request_date, days)
    mb = ctx.profile.min_balance
    return Forecast(ser, safe_amount(ser, mb, req.amount),
                    earliest_full(ser, mb, req.amount, rolling=cfg.window == "rolling"))


def candidate_plans(ctx: UserContext, req: Request, options: list[Option], fc: Forecast,
                    changes: tuple[Change, ...] = ()) -> list[Plan]:
    """Every eligible plan that is safe and completes by the desired date."""
    p, amt, rd = ctx.profile, req.amount, req.request_date
    plans: list[Plan] = []
    if "full_payment" in p.methods and fc.earliest is not None and fc.earliest <= req.due:
        method: Method = "full_payment" if fc.earliest == rd else "wait"
        plans.append(Plan(method, ((fc.earliest, amt),), None, changes, amt))
    if ("partial_payment" in p.methods and req.allows_partial and 0 < fc.safe < amt
            and fc.earliest is not None and rd < fc.earliest <= req.due):
        pays = ((rd, fc.safe), (fc.earliest, round(amt - fc.safe, 2)))
        if payments_safe(fc.ser, pays, p.min_balance):
            plans.append(Plan("partial_payment", pays, None, changes, amt))
    if "installments" in p.methods and p.max_installment_months is not None:
        for o in options:
            if o.method != "installments" or o.n > p.max_installment_months:
                continue
            sched = tuple(option_schedule(o))
            if sched[-1][0] <= req.due and payments_safe(fc.ser, sched, p.min_balance):
                plans.append(Plan("installments", sched, o.option_id, changes, o.total))
    return plans


def status_for(plan: Plan, req: Request) -> str:
    if plan.method == "wait":
        return "affordable_later"
    if plan.method == "full_payment" and not plan.changes and plan.payments[0][0] == req.request_date:
        return "affordable_now"
    return "affordable_with_plan"


def decide(ctx: UserContext, req: Request, options: list[Option], cfg: ForecastConfig,
           amendments: Sequence["Amendment"] = ()) -> Decision:
    fc = forecast(ctx, req, cfg, amendments)
    plans = candidate_plans(ctx, req, options, fc)
    if not plans:
        from .changes import plans_with_changes  # spending changes only when nothing else works
        plans = plans_with_changes(ctx, req, options, cfg, amendments)
    if plans:
        best = min(plans, key=Plan.rank_key)
        return Decision(fc.safe, status_for(best, req), best.method, best, fc.earliest, best.changes)
    status = "affordable_later" if fc.earliest is not None else "not_affordable"
    return Decision(fc.safe, status, "not_recommended", None, fc.earliest, ())
