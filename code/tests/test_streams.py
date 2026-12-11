from datetime import date

import pytest

from buyorwait.data import Dataset
from buyorwait.fx import RateTable
from buyorwait.streams import detect
from tests.helpers import ev, every, monthly

FX = RateTable([])
AS_OF = date(2025, 6, 1)


def _detect(events, method="max3"):
    return detect(events, "INR", AS_OF, FX, method)


def test_monthly_rent() -> None:
    streams, var = _detect(monthly(date(2025, 1, 4), 5, 5000.0, category="rent"))
    assert len(streams) == 1 and not var
    s = streams[0]
    assert (s.cadence_days, s.amount, s.last_date) == (30, 5000.0, date(2025, 5, 4))
    assert s.stream_id == "rent:debit:d4"


def test_salary_split_into_substreams() -> None:
    evs = monthly(date(2025, 2, 15), 4, 1000.0, category="salary", direction="credit") + \
        monthly(date(2025, 2, 22), 4, 300.0, category="salary", direction="credit")
    streams, _ = _detect(evs)
    assert sorted(s.amount for s in streams) == [300.0, 1000.0]


def test_changed_then_held_amount() -> None:
    evs = monthly(date(2025, 2, 15), 2, 1441.0, category="salary", direction="credit") + \
        monthly(date(2025, 4, 15), 2, 1037.52, category="salary", direction="credit")
    (s,), _ = _detect(evs)
    assert s.amount == 1037.52


def test_weekly_payout() -> None:
    (s,), _ = _detect(every(date(2025, 4, 20), 6, 7, 200.0, category="salary", direction="credit"))
    assert s.cadence_days == 7


def test_inactive_stream_dropped() -> None:
    streams, _ = _detect(monthly(date(2024, 12, 2), 4, 900.0, category="gym"))
    assert streams == []


def test_two_events_no_stream() -> None:
    assert _detect(monthly(date(2025, 4, 2), 2, 900.0, category="gym")) == ([], [])


def test_no_invented_income_from_irregular_credits() -> None:
    evs = [ev(date(2025, 5, d), 500.0, "salary", "credit") for d in (1, 4, 15)] + \
        [ev(date(2025, 4, 6), 500.0, "salary", "credit")]
    streams, var = _detect(evs)
    assert not [s for s in streams if s.direction == "credit"] and not var


@pytest.mark.parametrize("method,rate", [("max3", 30.0), ("mean90", 20.0), ("last30", 10.0)])
def test_variable_methods(method: str, rate: float) -> None:
    # windows (as_of-30, as_of], (as_of-60, as_of-30], (as_of-90, as_of-60] total 300, 600, 900
    evs = [ev(date(2025, 5, d), 75.0, "groceries") for d in (3, 10, 17, 24)]
    evs += [ev(date(2025, 4, d), 150.0, "groceries") for d in (5, 12, 19, 26)]
    evs += [ev(date(2025, 3, d), 225.0, "groceries") for d in (6, 13, 20, 27)]
    _, var = _detect(evs, method)
    assert len(var) == 1 and var[0].daily_rate == pytest.approx(rate)


def test_user16_rent_stream(ds: Dataset) -> None:
    req = date(2023, 8, 12)
    streams, _ = detect(ds.events["user_16"], "INR", req, RateTable(ds.rates), "max3")
    rent = [s for s in streams if s.category == "rent"]
    assert rent and rent[0].amount == 57100.0
