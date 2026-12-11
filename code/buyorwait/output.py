"""Output row type, number formatting and CSV writing."""
from __future__ import annotations

import csv
from dataclasses import astuple, dataclass
from pathlib import Path

COLUMNS = ("request_id", "amount_safe_to_pay", "affordability_status",
           "recommended_payment_method", "payment_plan", "earliest_date_for_full_payment",
           "spending_changes_needed", "decision_explanation")


@dataclass(frozen=True)
class OutputRow:
    request_id: str
    amount_safe_to_pay: str
    affordability_status: str
    recommended_payment_method: str
    payment_plan: str
    earliest_date_for_full_payment: str
    spending_changes_needed: str
    decision_explanation: str

    @classmethod
    def from_dict(cls, d: dict[str, str]) -> "OutputRow":
        return cls(*(d.get(c, "") for c in COLUMNS))


def format_amount(x: float) -> str:
    """Shortest decimal form at cent precision: 25256, 603.3, 87170.56."""
    cents = round(x * 100)
    if cents % 100 == 0:
        return str(cents // 100)
    return f"{cents / 100:.2f}".rstrip("0")


def format_plan_amount(x: float) -> str:
    """Plan amounts: bare integers, otherwise exactly two decimals (620.40)."""
    cents = round(x * 100)
    if cents % 100 == 0:
        return str(cents // 100)
    return f"{cents / 100:.2f}"


def write_rows(rows: list[OutputRow], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(COLUMNS)
        for r in rows:
            w.writerow(astuple(r))


def read_rows(path: Path) -> dict[str, OutputRow]:
    with path.open(encoding="utf-8", newline="") as f:
        return {r["request_id"]: OutputRow.from_dict(r) for r in csv.DictReader(f)}
