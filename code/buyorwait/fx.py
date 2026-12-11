"""Dated currency conversion using the fixed rate table."""
from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from datetime import date

from .data import Rate


class RateTable:
    """Latest rate on or before a date; direct pair first, inverse pair second."""

    def __init__(self, rates: list[Rate]) -> None:
        pairs: dict[tuple[str, str], list[tuple[date, float]]] = defaultdict(list)
        for r in rates:
            pairs[(r.src, r.dst)].append((r.on, r.rate))
        self._dates = {k: [d for d, _ in sorted(v)] for k, v in pairs.items()}
        self._rates = {k: [x for _, x in sorted(v)] for k, v in pairs.items()}

    def _lookup(self, src: str, dst: str, on: date) -> float | None:
        dates = self._dates.get((src, dst))
        if not dates:
            return None
        i = bisect_right(dates, on)
        return self._rates[(src, dst)][i - 1] if i else None

    def rate(self, src: str, home: str, on: date) -> float | None:
        if src == home:
            return 1.0
        direct = self._lookup(src, home, on)
        if direct is not None:
            return direct
        inverse = self._lookup(home, src, on)
        return 1.0 / inverse if inverse else None

    def to_home(self, amount: float, src: str, home: str, on: date) -> float | None:
        r = self.rate(src, home, on)
        return None if r is None else amount * r
