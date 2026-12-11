"""Recurring-stream and variable-spend detection from settled history (design Q3)."""
from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from .data import Event
from .fx import RateTable

LOOKBACK_DAYS = 180
EXCLUDED_TYPES = {"refund", "investment_purchase", "investment_sale", "investment_valuation"}
VariableMethod = Literal["max3", "mean90", "last30"]


@dataclass(frozen=True)
class Stream:
    stream_id: str
    category: str
    direction: str
    cadence_days: int
    last_date: date
    amount: float
    currency: str
    amount_home: float
    last_event_id: str
    flexibility: str
    min_allowed: float | None
    description: str


@dataclass(frozen=True)
class VariableSpend:
    category: str
    daily_rate: float
    events: tuple[str, ...]


def cadence(gap: float) -> int | None:
    if 6 <= gap <= 8:
        return 7
    if 13 <= gap <= 16:
        return 14
    if 27 <= gap <= 32:
        return 30
    return None


def _eligible(events: list[Event], as_of: date) -> list[Event]:
    lo = as_of - timedelta(days=LOOKBACK_DAYS)
    return [e for e in events if e.status == "settled" and e.direction in ("debit", "credit")
            and e.event_type not in EXCLUDED_TYPES and e.settlement_date is not None
            and lo < e.settlement_date <= as_of]


def _dom_buckets(es: list[Event]) -> list[list[Event]]:
    buckets: list[list[Event]] = []
    for e in sorted(es, key=lambda e: (e.settlement_date.day, e.settlement_date)):
        if buckets and e.settlement_date.day - buckets[-1][-1].settlement_date.day <= 3:
            buckets[-1].append(e)
        else:
            buckets.append([e])
    return buckets


def _split(key: tuple[str, str], es: list[Event]) -> dict[str, list[Event]]:
    """Split a category into day-of-month sub-streams when most events cluster that way."""
    buckets = _dom_buckets(es)
    clustered = sum(len(b) for b in buckets if len(b) >= 3)
    if clustered and clustered >= 0.8 * len(es):
        return {f"{key[0]}:{key[1]}:d{b[0].settlement_date.day}": b for b in buckets}
    return {f"{key[0]}:{key[1]}:d0": es}


def _steady_amount(amounts: list[float]) -> float | None:
    last3 = amounts[-3:]
    if len(last3) == 3 and statistics.mean(last3) > 0 and \
            statistics.pstdev(last3) / statistics.mean(last3) < 0.1:
        return last3[-1]
    if len(amounts) >= 2 and abs(amounts[-1] - amounts[-2]) <= 0.01 * abs(amounts[-1]):
        return amounts[-1]
    return None


def _as_stream(sid: str, es: list[Event], home: str, as_of: date, fx: RateTable) -> Stream | None:
    es = sorted(es, key=lambda e: e.settlement_date)
    if len(es) < 3:
        return None
    ds = [e.settlement_date for e in es]
    g = cadence(statistics.median((b - a).days for a, b in zip(ds, ds[1:])))
    if g is None or ds[-1] < as_of - timedelta(days=int(1.5 * g)):
        return None
    known = [e for e in es if e.amount is not None]
    amt = _steady_amount([e.amount for e in known])
    if amt is None:
        return None
    last = es[-1]
    home_amt = fx.to_home(amt, last.currency, home, last.settlement_date)
    if home_amt is None:
        return None
    return Stream(sid, last.category, last.direction, g, ds[-1], amt, last.currency, home_amt,
                  last.event_id, last.flexibility, last.min_allowed, last.description)


def _variable(category: str, es: list[Event], home: str, as_of: date, fx: RateTable,
              method: VariableMethod) -> VariableSpend | None:
    recent = [e for e in es if e.settlement_date > as_of - timedelta(days=90)]
    if len(recent) < 4:
        return None

    def window(lo: int, hi: int) -> float:
        return sum(fx.to_home(e.amount, e.currency, home, e.settlement_date) or 0.0
                   for e in recent if e.amount is not None
                   and as_of - timedelta(days=hi) < e.settlement_date <= as_of - timedelta(days=lo))
    w = [window(0, 30), window(30, 60), window(60, 90)]
    rate = {"max3": max(w) / 30, "mean90": sum(w) / 90, "last30": w[0] / 30}[method]
    return VariableSpend(category, rate, tuple(e.event_id for e in recent))


def detect(events: list[Event], home: str, as_of: date, fx: RateTable,
           variable_method: VariableMethod = "max3") -> tuple[list[Stream], list[VariableSpend]]:
    """Return steady recurring streams and per-category variable debit spend."""
    groups: dict[tuple[str, str], list[Event]] = defaultdict(list)
    for e in _eligible(events, as_of):
        groups[(e.category, e.direction)].append(e)
    streams: list[Stream] = []
    leftovers: dict[str, list[Event]] = defaultdict(list)
    for key, es in sorted(groups.items()):
        for sid, sub in _split(key, es).items():
            s = _as_stream(sid, sub, home, as_of, fx)
            if s:
                streams.append(s)
            elif key[1] == "debit":
                leftovers[key[0]].extend(sub)
    variable = [v for cat, es in sorted(leftovers.items())
                if (v := _variable(cat, es, home, as_of, fx, variable_method))]
    return streams, variable
