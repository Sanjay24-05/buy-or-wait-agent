"""Score predictions against the 25 public samples and validate the output contract.

Usage:
    python code/evaluation/score.py PRED_CSV [--snapshot DIR] [--diffs]
"""
from __future__ import annotations

import argparse
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
if str(CODE) not in sys.path:
    sys.path.insert(0, str(CODE))

from buyorwait.data import Dataset, load_dataset  # noqa: E402
from buyorwait.output import COLUMNS, OutputRow, read_rows  # noqa: E402
from buyorwait.validator import check_row  # noqa: E402

DATASET = CODE.parent / "dataset"
EXACT = {"status": "affordability_status", "method": "recommended_payment_method",
         "plan": "payment_plan", "earliest": "earliest_date_for_full_payment",
         "changes": "spending_changes_needed"}


@dataclass
class ScoreReport:
    n: int
    exact: dict[str, int]
    amount_within_1: int
    amount_mean_rel_err: float
    diffs: dict[str, dict[str, tuple[str, str]]] = field(default_factory=dict)

    def headline(self) -> str:
        return (f"amount {self.amount_within_1}/{self.n}, status {self.exact['status']}/{self.n}, "
                f"plan {self.exact['plan']}/{self.n}, earliest {self.exact['earliest']}/{self.n}")


def score(pred: dict[str, OutputRow], gold: list[dict[str, str]]) -> ScoreReport:
    exact = dict.fromkeys(EXACT, 0)
    within, rel, diffs = 0, 0.0, {}
    for g in gold:
        rid = g["request_id"]
        p = pred.get(rid) or OutputRow(rid, "", "", "", "", "", "", "")
        d = {}
        for key, col in EXACT.items():
            if getattr(p, col) == g[col]:
                exact[key] += 1
            else:
                d[key] = (getattr(p, col), g[col])
        try:
            err = abs(float(p.amount_safe_to_pay) - float(g["amount_safe_to_pay"]))
        except ValueError:
            err = float(g["requested_amount"])
        within += err <= 1.0
        rel += err / float(g["requested_amount"])
        if err > 1.0:
            d["amount"] = (p.amount_safe_to_pay, g["amount_safe_to_pay"])
        if d:
            diffs[rid] = d
    return ScoreReport(len(gold), exact, within, rel / len(gold), diffs)


def validate_file(pred: dict[str, OutputRow], ds: Dataset) -> dict[str, list[str]]:
    errs = {}
    for req in ds.requests:
        row = pred.get(req.request_id)
        if row is None:
            errs[req.request_id] = ["missing row"]
            continue
        e = check_row(row, req, ds.profiles[req.user_id], ds.options.get(req.request_id, []),
                      ds.events.get(req.user_id, []))
        if e:
            errs[req.request_id] = e
    extra = set(pred) - {r.request_id for r in ds.requests}
    if extra:
        errs["<extra>"] = sorted(extra)
    return errs


def snapshot_diff(pred_path: Path, snap_dir: Path) -> dict[str, int] | None:
    """Count changed rows per column versus the previous snapshot, then replace it."""
    snap_dir.mkdir(parents=True, exist_ok=True)
    prev_path = snap_dir / pred_path.name
    changed = None
    if prev_path.exists():
        prev, cur = read_rows(prev_path), read_rows(pred_path)
        changed = {c: sum(getattr(cur[r], c) != getattr(prev.get(r, cur[r]), c) for r in cur)
                   for c in COLUMNS[1:]}
    shutil.copyfile(pred_path, prev_path)
    return changed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pred", type=Path)
    ap.add_argument("--snapshot", type=Path)
    ap.add_argument("--diffs", action="store_true")
    a = ap.parse_args(argv)
    pred = read_rows(a.pred)
    is_samples = all(int(r.split("_")[1]) <= 25 for r in pred)
    ds = load_dataset(DATASET, split="samples" if is_samples else "eval")
    errs = validate_file(pred, ds)
    print(f"contract: {len(ds.requests) - len(errs)}/{len(ds.requests)} rows valid")
    for rid, e in list(errs.items())[:20]:
        print(f"  {rid}: {'; '.join(e)}")
    if is_samples:
        rep = score(pred, ds.samples)
        print(f"samples: {rep.headline()}, method {rep.exact['method']}/25, "
              f"changes {rep.exact['changes']}/25, amount mean rel err {rep.amount_mean_rel_err:.1%}")
        if a.diffs:
            for rid, d in rep.diffs.items():
                print(f"  {rid}: " + "; ".join(f"{k} {p!r} vs gold {g!r}" for k, (p, g) in d.items()))
    if a.snapshot:
        ch = snapshot_diff(a.pred, a.snapshot)
        print("snapshot: first snapshot saved" if ch is None else
              "snapshot changes vs previous: " + ", ".join(f"{k}={v}" for k, v in ch.items()))
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
