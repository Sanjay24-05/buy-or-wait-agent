from dataclasses import replace

import pytest

from buyorwait.data import Dataset
from buyorwait.output import OutputRow
from buyorwait.validator import check_row


def _gold(sds: Dataset, rid: str) -> tuple[OutputRow, tuple]:
    g = next(s for s in sds.samples if s["request_id"] == rid)
    row = OutputRow.from_dict(g)
    req = next(r for r in sds.requests if r.request_id == rid)
    ctx = (req, sds.profiles[req.user_id], sds.options.get(rid, []), sds.events[req.user_id])
    return row, ctx


def test_validator_accepts_all_samples(sds: Dataset) -> None:
    for g in sds.samples:
        row, ctx = _gold(sds, g["request_id"])
        assert check_row(row, *ctx) == [], g["request_id"]


@pytest.mark.parametrize("rid,change", [
    ("request_01", {"amount_safe_to_pay": "25257"}),
    ("request_01", {"earliest_date_for_full_payment": "2024-03-04"}),
    ("request_19", {"payment_plan": "2024-09-04:28820|2024-09-15:10000"}),
    ("request_02", {"payment_plan": "2025-08-08:15952906.67|2025-09-07:15952906.67|2025-10-08:15952906.67"}),
    ("request_06", {"spending_changes_needed": "stop:event_475"}),
    ("request_21", {"spending_changes_needed": "stop:event_1815|stop:event_1816|reduce_to:event_1816:23.50"}),
    ("request_21", {"spending_changes_needed": "stop:event_1815|stop:event_1816|stop:event_1814|stop:event_1813"}),
    ("request_01", {"affordability_status": "affordable_later"}),
    ("request_05", {"payment_plan": "2026-01-12:15488"}),
    ("request_14", {"recommended_payment_method": "wait", "affordability_status": "affordable_later",
                    "payment_plan": "2025-10-04:5414.20", "earliest_date_for_full_payment": "2025-10-04"}),
])
def test_validator_rejects(sds: Dataset, rid: str, change: dict[str, str]) -> None:
    row, ctx = _gold(sds, rid)
    assert check_row(replace(row, **change), *ctx) != []
