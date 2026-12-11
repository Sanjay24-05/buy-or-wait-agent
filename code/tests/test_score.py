from dataclasses import replace

from buyorwait.data import Dataset
from buyorwait.output import OutputRow
from evaluation.score import score


def test_score_perfect(sds: Dataset) -> None:
    pred = {g["request_id"]: OutputRow.from_dict(g) for g in sds.samples}
    rep = score(pred, sds.samples)
    for col in ("status", "method", "plan", "earliest", "changes"):
        assert rep.exact[col] == 25
    assert rep.amount_within_1 == 25
    assert rep.amount_mean_rel_err == 0.0


def test_score_counts_misses(sds: Dataset) -> None:
    pred = {g["request_id"]: OutputRow.from_dict(g) for g in sds.samples}
    pred["request_01"] = replace(pred["request_01"], amount_safe_to_pay="20000",
                                 affordability_status="not_affordable")
    rep = score(pred, sds.samples)
    assert rep.exact["status"] == 24
    assert rep.amount_within_1 == 24
    assert rep.diffs["request_01"]["status"] == ("not_affordable", "affordable_now")
