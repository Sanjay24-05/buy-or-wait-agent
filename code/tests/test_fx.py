from datetime import date

import pytest

from buyorwait.data import Dataset, Rate
from buyorwait.fx import RateTable

RATES = [Rate(date(2025, 1, 1), "USD", "INR", 80.0), Rate(date(2025, 2, 1), "USD", "INR", 90.0),
         Rate(date(2025, 1, 1), "EUR", "ZAR", 20.0)]


def test_same_currency() -> None:
    assert RateTable(RATES).to_home(12.5, "INR", "INR", date(2020, 1, 1)) == 12.5


def test_latest_rate_on_or_before() -> None:
    t = RateTable(RATES)
    assert t.to_home(2, "USD", "INR", date(2025, 1, 31)) == 160.0
    assert t.to_home(2, "USD", "INR", date(2025, 2, 1)) == 180.0
    assert t.to_home(2, "USD", "INR", date(2026, 1, 1)) == 180.0


def test_inverse_pair() -> None:
    assert RateTable(RATES).to_home(40, "ZAR", "EUR", date(2025, 3, 1)) == pytest.approx(2.0)


def test_no_rate() -> None:
    t = RateTable(RATES)
    assert t.to_home(1, "IDR", "INR", date(2025, 3, 1)) is None
    assert t.to_home(1, "USD", "INR", date(2024, 12, 31)) is None


def test_historical_foreign_events_use_own_settlement_row(ds: Dataset) -> None:
    t = RateTable(ds.rates)
    exact = {(r.on, r.src, r.dst): r.rate for r in ds.rates}
    n = 0
    for user, evs in ds.events.items():
        home = ds.profiles[user].home_currency
        for e in evs:
            if e.currency != home and e.settlement_date and e.amount is not None:
                rate = exact[(e.settlement_date, e.currency, home)]
                assert t.to_home(e.amount, e.currency, home, e.settlement_date) == pytest.approx(e.amount * rate)
                n += 1
    assert n >= 130
