"""Spending-change search (design D6).

A change edits the history of one flexible recurring item (same user, description and
category): `stop` zeroes it, `reduce_to` sets it to minimum_allowed_amount. Streams and
variable spend are then re-detected, so a change on a monthly subscription and a change on
an item inside variable dining spend are modelled the same way.
"""
from __future__ import annotations

import itertools
from collections import defaultdict
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING, Literal, Sequence

from .data import Event, Option, Request
from .forecast import HORIZON, Change, ForecastConfig, UserContext, build_flows, redetect
from .output import format_plan_amount
from .streams import LOOKBACK_DAYS

if TYPE_CHECKING:
    from .evidence.schemas import Amendment
    from .plans import Plan

MAX_CHANGES = 3
Order = Literal["fewest_first", "least_cut_first"]
ORDER: Order = "least_cut_first"  # D6 as revised 2026-12-11; toggle kept


def render(c: Change) -> str:
    if c.action == "stop":
        return f"stop:{c.event_id}"
    return f"reduce_to:{c.event_id}:{format_plan_amount(c.new_amount or 0.0)}"


def _items(ctx: UserContext) -> dict[str, list[Event]]:
    """Flexible recurring items: >= 2 settled occurrences in the lookback window."""
    if ctx.as_of is None:
        return {}
    lo = ctx.as_of - timedelta(days=LOOKBACK_DAYS)
    items: dict[str, list[Event]] = defaultdict(list)
    for e in ctx.events:
        if (e.status == "settled" and e.direction == "debit" and e.flexibility != "fixed"
                and e.settlement_date and lo < e.settlement_date <= ctx.as_of):
            items[f"item:{e.category}:{e.description}"].append(e)
    return {k: sorted(v, key=lambda e: e.settlement_date) for k, v in items.items() if len(v) >= 2}


def candidates(ctx: UserContext) -> list[list[Change]]:
    """Per item, the allowed alternatives (reduce first, then stop)."""
    p, out = ctx.profile, []
    for key, es in sorted(_items(ctx).items()):
        last = es[-1]
        if last.category in p.protect:
            continue
        alts = []
        if (last.flexibility in ("reducible", "reducible_or_stoppable") and last.category in p.reduce_ok
                and last.min_allowed is not None and last.amount and last.min_allowed < last.amount):
            alts.append(Change("reduce_to", last.event_id, last.min_allowed, key))
        if last.flexibility in ("stoppable", "reducible_or_stoppable") and last.category in p.stop_ok:
            alts.append(Change("stop", last.event_id, None, key))
        if alts:
            out.append(alts)
    return out


def editable(e: Event, action: str, ctx: UserContext) -> bool:
    """Only flexible-flagged rows in a category the user permits for this action."""
    p = ctx.profile
    if e.category in p.protect or e.status != "settled" or e.amount is None:
        return False
    if action == "stop":
        return e.flexibility in ("stoppable", "reducible_or_stoppable") and e.category in p.stop_ok
    return e.flexibility in ("reducible", "reducible_or_stoppable") and e.category in p.reduce_ok


def apply_changes(ctx: UserContext, changes: Sequence[Change]) -> UserContext:
    """Edit the history of the changed items, then re-detect streams and variable spend."""
    by_item = {c.stream_id: c for c in changes}
    edited = []
    for e in ctx.events:
        c = by_item.get(f"item:{e.category}:{e.description}")
        if c and editable(e, c.action, ctx):
            e = replace(e, amount=0.0 if c.action == "stop" else min(e.amount, c.new_amount or 0.0))
        edited.append(e)
    return redetect(ctx, edited)


def _outflow(ctx: UserContext, req: Request, cfg: ForecastConfig) -> float:
    return -sum(f.amount for f in build_flows(ctx, req.request_date, HORIZON, cfg) if f.amount < 0)


def _order_key(combo: tuple[Change, ...], cut: dict[Change, float], order: Order) -> tuple:
    total = round(sum(cut[c] for c in combo), 2)
    stops = sum(c.action == "stop" for c in combo)
    ids = tuple(sorted(c.event_id for c in combo))
    return (len(combo), total, stops, ids) if order == "fewest_first" else (total, len(combo), stops, ids)


def ranked_combos(ctx: UserContext, req: Request, cfg: ForecastConfig,
                  order: Order | None = None) -> list[tuple[Change, ...]]:
    alts = candidates(ctx)
    base = _outflow(ctx, req, cfg)
    cut = {c: base - _outflow(apply_changes(ctx, [c]), req, cfg) for a in alts for c in a}
    combos = []
    for k in range(1, min(MAX_CHANGES, len(alts)) + 1):
        for items in itertools.combinations(alts, k):
            combos += [combo for combo in itertools.product(*items) if all(cut[c] > 0 for c in combo)]
    return sorted(combos, key=lambda cb: _order_key(cb, cut, order or ORDER))


def plans_with_changes(ctx: UserContext, req: Request, options: list[Option], cfg: ForecastConfig,
                       amendments: Sequence["Amendment"] = (), order: Order | None = None) -> list["Plan"]:
    """Plans for the first change set (in D6 order) that makes any plan feasible."""
    from .plans import candidate_plans, forecast
    for combo in ranked_combos(ctx, req, cfg, order):
        ctx2 = apply_changes(ctx, combo)
        plans = candidate_plans(ctx2, req, options, forecast(ctx2, req, cfg, amendments), combo)
        # wait/partial are pinned to the no-change earliest date by the contract, so a
        # change-enabled plan can only be full payment today or a supplied installment plan
        plans = [p for p in plans if p.method in ("full_payment", "installments")]
        if plans:
            return plans
    return []
