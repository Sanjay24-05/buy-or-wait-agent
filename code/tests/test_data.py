from datetime import date

from buyorwait.data import Dataset


def test_counts(ds: Dataset, sds: Dataset) -> None:
    assert len(ds.profiles) == 275
    assert len(ds.requests) == 250
    assert len(sds.requests) == 25
    assert len(sds.samples) == 25
    assert sum(len(v) for v in ds.options.values()) == 790
    assert len(ds.images_by_event) == 16


def test_blank_amount_is_none(ds: Dataset) -> None:
    ev = next(e for e in ds.events["user_16"] if e.event_id == "event_1442")
    assert ev.amount is None
    assert ev.settlement_date == date(2023, 8, 16)


def test_profile_lists(ds: Dataset) -> None:
    p = ds.profiles["user_21"]
    assert "streaming" in p.stop_ok and "streaming" in p.reduce_ok
    assert p.max_installment_months is None
    assert ds.profiles["user_02"].max_installment_months == 7


def test_raw_amount_strings_kept(sds: Dataset) -> None:
    req = next(r for r in sds.requests if r.request_id == "request_06")
    assert req.amount_raw == "620.4"
    assert req.amount == 620.4


def test_unrealized_has_no_settlement(ds: Dataset) -> None:
    ev = next(e for e in ds.events["user_21"] if e.event_id == "event_1856")
    assert ev.settlement_date is None
    assert ev.status == "unrealized"
