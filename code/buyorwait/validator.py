"""Deterministic output-contract validator (AGENTS.md 6.2, problem statement)."""
from __future__ import annotations

import re
from datetime import date, timedelta

from .data import Event, Option, Profile, Request
from .output import OutputRow

STATUSES = {"affordable_now", "affordable_with_plan", "affordable_later", "not_affordable"}
METHOD_STATUS = {
    "full_payment": {"affordable_now", "affordable_with_plan"},
    "partial_payment": {"affordable_with_plan"},
    "installments": {"affordable_with_plan"},
    "wait": {"affordable_later"},
    "not_recommended": {"affordable_later", "not_affordable"},
}
_PAY = re.compile(r"^(\d{4}-\d{2}-\d{2}):(\d+(?:\.\d{2})?)$")
_CHANGE = re.compile(r"^(stop):(\S+)$|^(reduce_to):(\S+):(\d+(?:\.\d+)?)$")
EPS = 0.005


def parse_plan(plan: str) -> list[tuple[date, float]] | None:
    """Parse `d:amt|d:amt`; None if malformed. `none` -> []."""
    if plan == "none":
        return []
    out = []
    for part in plan.split("|"):
        m = _PAY.match(part)
        if not m:
            return None
        out.append((date.fromisoformat(m.group(1)), float(m.group(2))))
    return out


def option_schedule(o: Option) -> list[tuple[date, float]]:
    return [(o.first_date + timedelta(days=o.freq_days * k), o.payment_amount) for k in range(o.n)]


def _num(s: str) -> float | None:
    try:
        return float(s)
    except ValueError:
        return None


def _check_basic(row: OutputRow, req: Request, profile: Profile) -> list[str]:
    errs = []
    safe = _num(row.amount_safe_to_pay)
    if safe is None or not (-EPS <= safe <= req.amount + EPS):
        errs.append(f"amount_safe_to_pay {row.amount_safe_to_pay!r} outside [0, {req.amount}]")
    st, m = row.affordability_status, row.recommended_payment_method
    if st not in STATUSES or m not in METHOD_STATUS:
        return errs + [f"bad enum status={st!r} method={m!r}"]
    if st not in METHOD_STATUS[m]:
        errs.append(f"status {st} incompatible with method {m}")
    needed = "full_payment" if m == "wait" else m
    if m != "not_recommended" and needed not in profile.methods:
        errs.append(f"method {m} not accepted by user ({sorted(profile.methods)})")
    e = row.earliest_date_for_full_payment
    if e:
        ed = date.fromisoformat(e)
        if not req.request_date <= ed <= req.request_date + timedelta(days=90):
            errs.append(f"earliest {e} outside forecast window")
    if st == "affordable_now" and e != req.request_date.isoformat():
        errs.append("affordable_now requires earliest == request_date")
    return errs


def _check_plan(row: OutputRow, req: Request, profile: Profile, options: list[Option]) -> list[str]:
    plan = parse_plan(row.payment_plan)
    m = row.recommended_payment_method
    if plan is None:
        return [f"malformed payment_plan {row.payment_plan!r}"]
    if [d for d, _ in plan] != sorted(d for d, _ in plan):
        return ["payment_plan not chronological"]
    if m == "not_recommended":
        return [] if not plan else ["not_recommended must have plan none"]
    if not plan:
        return [f"{m} requires a payment plan"]
    if plan[-1][0] > req.due:
        return ["plan completes after desired_completion_date"]
    if m in ("full_payment", "wait"):
        return _check_single(plan, row, req)
    if m == "partial_payment":
        return _check_partial(plan, row, req)
    return _check_installments(plan, profile, options)


def _check_single(plan, row: OutputRow, req: Request) -> list[str]:
    if len(plan) != 1 or abs(plan[0][1] - req.amount) > EPS:
        return [f"{row.recommended_payment_method} must be one payment of {req.amount}"]
    if row.recommended_payment_method == "wait" and plan[0][0].isoformat() != row.earliest_date_for_full_payment:
        return ["wait payment must be on earliest_date_for_full_payment"]
    if row.recommended_payment_method == "full_payment" and plan[0][0] != req.request_date:
        return ["full_payment must be paid on request_date"]
    return []


def _check_partial(plan, row: OutputRow, req: Request) -> list[str]:
    safe = _num(row.amount_safe_to_pay) or 0.0
    errs = []
    if not req.allows_partial:
        errs.append("request does not allow partial payment")
    if not (EPS < safe < req.amount - EPS):
        errs.append("partial requires 0 < amount_safe_to_pay < requested_amount")
    if len(plan) != 2:
        return errs + ["partial plan must have exactly two payments"]
    (d1, a1), (d2, a2) = plan
    if d1 != req.request_date or abs(a1 - safe) > EPS:
        errs.append("first partial payment must be amount_safe_to_pay on request_date")
    if d2.isoformat() != row.earliest_date_for_full_payment:
        errs.append("second partial payment must be on earliest_date_for_full_payment")
    if abs(a1 + a2 - req.amount) > EPS:
        errs.append("partial payments must sum to requested_amount")
    return errs


def _check_installments(plan, profile: Profile, options: list[Option]) -> list[str]:
    for o in options:
        if o.method != "installments":
            continue
        sched = option_schedule(o)
        if len(sched) == len(plan) and all(
                d1 == d2 and abs(a1 - a2) <= EPS for (d1, a1), (d2, a2) in zip(sched, plan)):
            mim = profile.max_installment_months
            if mim is None or o.n > mim:
                return [f"{o.option_id} has {o.n} payments > max_installment_months {mim}"]
            return []
    return ["installment plan matches no supplied option"]


def _check_change(kind: str, ev: Event | None, eid: str, amt: float | None,
                  profile: Profile) -> list[str]:
    if ev is None:
        return [f"{eid} is not an event of this user"]
    if ev.category in profile.protect:
        return [f"{eid} is in protected category {ev.category}"]
    if kind == "stop":
        if ev.flexibility not in ("stoppable", "reducible_or_stoppable") or ev.category not in profile.stop_ok:
            return [f"{eid} may not be stopped"]
        return []
    if ev.flexibility not in ("reducible", "reducible_or_stoppable") or ev.category not in profile.reduce_ok:
        return [f"{eid} may not be reduced"]
    if ev.min_allowed is not None and amt is not None and amt < ev.min_allowed - EPS:
        return [f"{eid} reduced below minimum_allowed_amount {ev.min_allowed}"]
    return []


def _check_changes(row: OutputRow, profile: Profile, events: list[Event]) -> list[str]:
    s = row.spending_changes_needed
    if s == "none":
        return []
    parts = s.split("|")
    if len(parts) > 3:
        return ["more than three spending changes"]
    by_id = {e.event_id: e for e in events}
    errs, seen = [], set()
    for p in parts:
        m = _CHANGE.match(p)
        if not m:
            errs.append(f"malformed change {p!r}")
            continue
        kind, eid = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        if eid in seen:
            errs.append(f"{eid} changed twice")
        seen.add(eid)
        amt = float(m.group(5)) if m.group(5) else None
        errs += _check_change(kind, by_id.get(eid), eid, amt, profile)
    return errs


def check_row(row: OutputRow, req: Request, profile: Profile, options: list[Option],
              events: list[Event]) -> list[str]:
    """Return human-readable contract violations; empty list means valid."""
    if row.request_id != req.request_id:
        return [f"request_id mismatch {row.request_id} != {req.request_id}"]
    errs = _check_basic(row, req, profile)
    errs += _check_plan(row, req, profile, options)
    errs += _check_changes(row, profile, events)
    if not row.decision_explanation.strip():
        errs.append("empty decision_explanation")
    return errs
