"""Cash-flow ledger and day-by-day balance forecast (design Q3, D2)."""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import TYPE_CHECKING, Literal, Sequence

from .data import Dataset, Event, Profile, Request
from .fx import RateTable
from .streams import Stream, VariableSpend, VariableMethod, detect

if TYPE_CHECKING:
    from .evidence.schemas import Amendment

EPS = 0.005
HORIZON = 90


@dataclass(frozen=True)
class ForecastConfig:
    salary_mode: Literal["projected", "confirmed_only"] = "projected"
    variable_method: VariableMethod = "mean90"
    pending_mode: Literal["reserve", "in_balance"] = "reserve"
    window: Literal["fixed", "rolling"] = "fixed"


@dataclass(frozen=True)
class Flow:
    on: date
    amount: float  # signed, home currency
    kind: Literal["confirmed", "projected", "variable", "amendment"]
    ref: str
    stream_id: str | None = None


@dataclass(frozen=True)
class Change:
    action: Literal["stop", "reduce_to"]
    event_id: str
    new_amount: float | None
    stream_id: str


@dataclass
class UserContext:
    profile: Profile
    events: list[Event]
    streams: list[Stream]
    variable: list[VariableSpend]
    fx: RateTable
    image_amounts: dict[str, float] = field(default_factory=dict)
    as_of: date | None = None
    variable_method: VariableMethod = "mean90"

    @property
    def home(self) -> str:
        return self.profile.home_currency


def build_context(ds: Dataset, req: Request, cfg: ForecastConfig,
                  image_amounts: dict[str, float] | None = None) -> UserContext:
    fx = RateTable(ds.rates)
    events = ds.events.get(req.user_id, [])
    profile = ds.profiles[req.user_id]
    streams, variable = detect(events, profile.home_currency, req.request_date, fx,
                               cfg.variable_method)
    return UserContext(profile, events, streams, variable, fx, dict(image_amounts or {}),
                       req.request_date, cfg.variable_method)


def redetect(ctx: UserContext, events: list[Event]) -> UserContext:
    """Same context with streams and variable spend re-detected from edited history."""
    assert ctx.as_of is not None
    streams, variable = detect(events, ctx.home, ctx.as_of, ctx.fx, ctx.variable_method)
    return UserContext(ctx.profile, events, streams, variable, ctx.fx, ctx.image_amounts,
                       ctx.as_of, ctx.variable_method)


def event_amount(ctx: UserContext, e: Event) -> float | None:
    """Native amount, falling back to an extracted image amount for blank rows."""
    return e.amount if e.amount is not None else ctx.image_amounts.get(e.event_id)


def _confirmed(ctx: UserContext, start: date, cfg: ForecastConfig) -> list[Flow]:
    out = []
    for e in ctx.events:
        if e.status not in ("pending", "scheduled") or e.settlement_date is None:
            continue
        if e.direction == "credit" and (e.status != "scheduled" or e.event_type == "refund"):
            continue  # pending credits never count
        if e.direction == "debit" and e.status == "pending" and cfg.pending_mode == "in_balance":
            continue
        amt = event_amount(ctx, e)
        home = None if amt is None else ctx.fx.to_home(amt, e.currency, ctx.home, e.settlement_date)
        if home is None:
            continue
        sign = 1 if e.direction == "credit" else -1
        out.append(Flow(max(e.settlement_date, start), sign * home, "confirmed", e.event_id))
    return out


def add_month(d: date, k: int, dom: int) -> date:
    m = d.month - 1 + k
    y, m = d.year + m // 12, m % 12 + 1
    for day in (dom, 30, 29, 28):
        try:
            return date(y, m, day)
        except ValueError:
            continue
    raise ValueError(d)


def stream_dates(s: Stream, start: date, end: date) -> list[date]:
    out, k = [], 1
    while True:
        d = add_month(s.last_date, k, s.last_date.day) if s.cadence_days == 30 \
            else s.last_date + timedelta(days=s.cadence_days * k)
        k += 1
        if d > end:
            return out
        if d > start or (d == start and s.direction == "debit"):
            out.append(d)


def _projected(ctx: UserContext, start: date, end: date, cfg: ForecastConfig,
               confirmed: list[Flow], changes: Sequence[Change]) -> list[Flow]:
    by_ref = {e.event_id: e for e in ctx.events}
    taken: dict[tuple[str, str], list[date]] = defaultdict(list)
    for f in confirmed:
        e = by_ref[f.ref]
        taken[(e.category, e.direction)].append(e.settlement_date)
    change = {c.stream_id: c for c in changes}
    out = []
    for s in ctx.streams:
        if s.category == "salary" and s.direction == "credit" and cfg.salary_mode == "confirmed_only":
            continue
        c = change.get(s.stream_id)
        if c and c.action == "stop":
            continue
        native = c.new_amount if c and c.new_amount is not None else s.amount
        for d in stream_dates(s, start, end):
            if any(abs((d - t).days) <= s.cadence_days // 2 for t in taken[(s.category, s.direction)]):
                continue
            home = ctx.fx.to_home(native, s.currency, ctx.home, d)
            if home is not None:
                out.append(Flow(d, home if s.direction == "credit" else -home, "projected",
                                s.last_event_id, s.stream_id))
    return out


def build_flows(ctx: UserContext, start: date, horizon_days: int, cfg: ForecastConfig,
                amendments: Sequence["Amendment"] = (), changes: Sequence[Change] = ()) -> list[Flow]:
    end = start + timedelta(days=horizon_days)
    confirmed = _confirmed(ctx, start, cfg)
    flows = confirmed + _projected(ctx, start, end, cfg, confirmed, changes)
    for v in ctx.variable:
        flows += [Flow(start + timedelta(days=i), -v.daily_rate, "variable", v.category)
                  for i in range(1, horizon_days + 1)]
    if amendments:
        from .evidence.apply import apply  # evidence layer is optional
        flows = apply(flows, list(amendments), ctx, start, horizon_days)
    return sorted(flows, key=lambda f: (f.on, f.ref))


def series(balance: float, flows: list[Flow], start: date, days: int = HORIZON) -> list[tuple[date, float]]:
    """Balance at end of each day, day 0 (= start) through `days` inclusive."""
    delta: dict[int, float] = defaultdict(float)
    for f in flows:
        delta[max(0, (f.on - start).days)] += f.amount
    out, bal = [], balance
    for i in range(days + 1):
        bal += delta.get(i, 0.0)
        out.append((start + timedelta(days=i), bal))
    return out


def floor_cents(x: float) -> float:
    return math.floor(x * 100 + 1e-6) / 100


def safe_amount(ser: list[tuple[date, float]], min_balance: float, cap: float,
                horizon_days: int = HORIZON) -> float:
    lowest = min(b for _, b in ser[: horizon_days + 1])
    return max(0.0, min(cap, floor_cents(lowest - min_balance)))


def _suffix_min(vals: list[float]) -> list[float]:
    out, m = [0.0] * len(vals), math.inf
    for i in range(len(vals) - 1, -1, -1):
        m = min(m, vals[i])
        out[i] = m
    return out


def earliest_full(ser: list[tuple[date, float]], min_balance: float, amount: float,
                  horizon_days: int = HORIZON, rolling: bool = False) -> date | None:
    """First day d <= horizon where paying `amount` on d keeps the window above the minimum."""
    vals = [b for _, b in ser]
    if not rolling:
        sm = _suffix_min(vals[: horizon_days + 1])
        return next((ser[i][0] for i in range(len(sm)) if sm[i] - amount >= min_balance - EPS), None)
    for i in range(min(horizon_days, len(vals) - 1) + 1):
        if min(vals[i: i + horizon_days + 1]) - amount >= min_balance - EPS:
            return ser[i][0]
    return None


def payments_safe(ser: list[tuple[date, float]], payments: Sequence[tuple[date, float]],
                  min_balance: float) -> bool:
    paid, pays, j = 0.0, sorted(payments), 0
    for d, b in ser:
        while j < len(pays) and pays[j][0] <= d:
            paid += pays[j][1]
            j += 1
        if b - paid < min_balance - EPS:
            return False
    return True
