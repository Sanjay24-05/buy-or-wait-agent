"""Builders for synthetic test data."""
from __future__ import annotations

from datetime import date, timedelta
from itertools import count

from buyorwait.data import Event, Profile

_ids = count(1)


def ev(on: date, amount: float | None, category: str = "rent", direction: str = "debit", *,
       status: str = "settled", event_type: str = "expense", currency: str = "INR",
       flexibility: str = "fixed", min_allowed: float | None = None, user: str = "u1",
       description: str = "", event_id: str | None = None, settle: date | None = None) -> Event:
    return Event(event_id or f"e{next(_ids)}", user, event_type, description or category, category,
                 direction, amount, currency, on, settle or on, status, None, flexibility, min_allowed)


def monthly(start: date, n: int, amount: float, **kw) -> list[Event]:
    out, d = [], start
    for _ in range(n):
        out.append(ev(d, amount, **kw))
        m = d.month % 12 + 1
        d = d.replace(year=d.year + (d.month == 12), month=m)
    return out


def every(start: date, n: int, days: int, amount: float, **kw) -> list[Event]:
    return [ev(start + timedelta(days=days * i), amount, **kw) for i in range(n)]


def profile(balance: float = 1000.0, min_balance: float = 200.0, *, methods=("full_payment",),
            max_inst: int | None = None, protect=(), reduce_ok=(), stop_ok=()) -> Profile:
    return Profile("u1", "INR", balance, min_balance, "", frozenset(protect), frozenset(reduce_ok),
                   frozenset(stop_ok), frozenset(methods), max_inst)
