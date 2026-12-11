"""Deterministic decision explanations in the samples' style (design D12)."""
from __future__ import annotations

from datetime import date

from .data import Event, Request
from .forecast import Change, UserContext
from .plans import Decision


def money(cur: str, x: float) -> str:
    cents = round(x * 100)
    s = f"{cents // 100:,}" if cents % 100 == 0 else f"{cents / 100:,.2f}"
    return f"{cur} {s}"


def long_date(d: date) -> str:
    return f"{d.day} {d.strftime('%B')} {d.year}"


def _describe(c: Change, events: dict[str, Event], cur: str) -> str:
    desc = events[c.event_id].description.lower() if c.event_id in events else c.event_id
    if c.action == "stop":
        return f"stop the {desc}"
    return f"reduce the {desc} to {money(cur, c.new_amount or 0.0)}"


def _changes_clause(d: Decision, ctx: UserContext, cur: str) -> str:
    by_id = {e.event_id: e for e in ctx.events}
    text = " and ".join(_describe(c, by_id, cur) for c in d.changes)
    return text[0].upper() + text[1:]


def _not_recommended(d: Decision, req: Request, ctx: UserContext, cur: str, mb: str) -> str:
    p = ctx.profile
    if p.methods == {"partial_payment"} and req.allows_partial and d.amount_safe > 0:
        return (f"Do not proceed with the {money(cur, req.amount)} request. Although "
                f"{money(cur, d.amount_safe)} is available today, the full amount cannot be "
                f"completed safely within 90 days.")
    return (f"Do not make this payment by {long_date(req.due)}. None of the available options "
            f"keeps the {mb} minimum protected.")


def explain(d: Decision, req: Request, ctx: UserContext, evidence_note: str | None = None) -> str:
    cur = ctx.home
    mb = money(cur, ctx.profile.min_balance)
    amt = money(cur, req.amount)
    plan = d.plan
    if plan is None:
        text = _not_recommended(d, req, ctx, cur, mb)
    elif plan.method == "full_payment" and d.changes:
        text = f"{_changes_clause(d, ctx, cur)}, then pay {amt} today. This leaves at least {mb} available."
    elif plan.method == "full_payment":
        text = f"Pay {amt} today. This leaves at least {mb} available over the next 90 days."
    elif plan.method == "wait":
        text = (f"Pay {amt} in full on {long_date(plan.payments[0][0])}. Paying earlier would take "
                f"the balance below the {mb} minimum.")
    elif plan.method == "partial_payment":
        (_, a1), (d2, a2) = plan.payments
        text = (f"Pay {money(cur, a1)} today and the remaining {money(cur, a2)} on {long_date(d2)}. "
                f"This completes the full request and keeps the {mb} minimum protected.")
    else:
        n, (first, each) = len(plan.payments), plan.payments[0]
        text = (f"Use {n} installments of {money(cur, each)}, starting {long_date(first)}. "
                f"This leaves at least {mb} available.")
    if plan is not None and plan.changes and plan.method != "full_payment":
        text = f"{_changes_clause(d, ctx, cur)}. {text}"
    return f"{text} {evidence_note}" if evidence_note else text
