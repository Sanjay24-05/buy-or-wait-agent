"""End-to-end run: dataset -> decisions -> validated output rows."""
from __future__ import annotations

from typing import Protocol

from .changes import render
from .data import Dataset, Request
from .explain import explain
from .forecast import ForecastConfig, UserContext, build_context
from .output import OutputRow, format_amount, format_plan_amount
from .plans import Decision, decide
from .validator import check_row


class EvidenceProvider(Protocol):
    def image_amounts(self, ds: Dataset, req: Request) -> dict[str, float]: ...

    def for_request(self, ctx: UserContext, req: Request) -> tuple[list, list, str | None]: ...


class ContractError(RuntimeError):
    pass


def to_row(req: Request, d: Decision, text: str) -> OutputRow:
    plan = "none" if d.plan is None else "|".join(
        f"{day.isoformat()}:{format_plan_amount(a)}" for day, a in d.plan.payments)
    return OutputRow(
        request_id=req.request_id,
        amount_safe_to_pay=format_amount(d.amount_safe),
        affordability_status=d.status,
        recommended_payment_method=d.method,
        payment_plan=plan,
        earliest_date_for_full_payment=d.earliest.isoformat() if d.earliest else "",
        spending_changes_needed="|".join(render(c) for c in d.changes) or "none",
        decision_explanation=text,
    )


def run_one(ds: Dataset, req: Request, cfg: ForecastConfig,
            evidence: EvidenceProvider | None) -> OutputRow:
    images = evidence.image_amounts(ds, req) if evidence else {}
    ctx = build_context(ds, req, cfg, images)
    amendments, note = [], None
    if evidence:
        amendments, _rejected, note = evidence.for_request(ctx, req)
    d = decide(ctx, req, ds.options.get(req.request_id, []), cfg, amendments)
    return to_row(req, d, explain(d, req, ctx, note))


def run(ds: Dataset, cfg: ForecastConfig, evidence: EvidenceProvider | None = None) -> list[OutputRow]:
    rows, errors = [], {}
    for req in ds.requests:
        row = run_one(ds, req, cfg, evidence)
        errs = check_row(row, req, ds.profiles[req.user_id], ds.options.get(req.request_id, []),
                         ds.events.get(req.user_id, []))
        if errs:
            errors[req.request_id] = errs
        rows.append(row)
    if errors:
        raise ContractError("; ".join(f"{k}: {v}" for k, v in list(errors.items())[:10]))
    return rows
