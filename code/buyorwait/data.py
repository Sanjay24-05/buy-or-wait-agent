"""Typed loading of the participant dataset (stdlib csv only)."""
from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class Profile:
    user_id: str
    home_currency: str
    balance: float
    min_balance: float
    priorities: str
    protect: frozenset[str]
    reduce_ok: frozenset[str]
    stop_ok: frozenset[str]
    methods: frozenset[str]
    max_installment_months: int | None


@dataclass(frozen=True)
class Event:
    event_id: str
    user_id: str
    event_type: str
    description: str
    category: str
    direction: str
    amount: float | None
    currency: str
    event_date: date
    settlement_date: date | None
    status: str
    linked_event_id: str | None
    flexibility: str
    min_allowed: float | None


@dataclass(frozen=True)
class Request:
    request_id: str
    user_id: str
    request_date: date
    request_type: str
    amount: float
    amount_raw: str
    due: date
    allows_partial: bool
    text: str


@dataclass(frozen=True)
class Option:
    option_id: str
    request_id: str
    method: str
    payment_amount: float
    payment_amount_raw: str
    n: int
    first_date: date
    freq_days: int
    fee: float
    total: float


@dataclass(frozen=True)
class Message:
    message_id: str
    user_id: str
    request_id: str | None
    related_event_id: str | None
    sent_at: datetime
    source_type: str
    text: str


@dataclass(frozen=True)
class ImageRef:
    image_id: str
    user_id: str
    request_id: str
    related_event_id: str
    path: Path


@dataclass(frozen=True)
class Rate:
    on: date
    src: str
    dst: str
    rate: float


@dataclass
class Dataset:
    profiles: dict[str, Profile]
    events: dict[str, list[Event]]
    requests: list[Request]
    samples: list[dict[str, str]]
    options: dict[str, list[Option]]
    messages: dict[str, list[Message]]
    images_by_event: dict[str, ImageRef]
    rates: list[Rate]


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _opt_float(s: str) -> float | None:
    return float(s) if s.strip() else None


def _opt_date(s: str) -> date | None:
    return date.fromisoformat(s) if s.strip() else None


def _set(s: str) -> frozenset[str]:
    return frozenset(x.strip() for x in s.split("|") if x.strip())


def _profile(r: dict[str, str]) -> Profile:
    mim = r["max_installment_months"].strip()
    return Profile(
        user_id=r["user_id"], home_currency=r["home_currency"],
        balance=float(r["current_available_balance"]),
        min_balance=float(r["minimum_balance_to_keep"]),
        priorities=r["financial_priorities"],
        protect=_set(r["expense_categories_to_protect"]),
        reduce_ok=_set(r["expense_categories_user_is_willing_to_reduce"]),
        stop_ok=_set(r["expense_categories_user_is_willing_to_stop"]),
        methods=_set(r["payment_methods_user_will_consider"]),
        max_installment_months=int(mim) if mim else None,
    )


def _event(r: dict[str, str]) -> Event:
    return Event(
        event_id=r["event_id"], user_id=r["user_id"], event_type=r["event_type"],
        description=r["description"], category=r["category"], direction=r["direction"],
        amount=_opt_float(r["amount"]), currency=r["currency"],
        event_date=date.fromisoformat(r["event_date"]),
        settlement_date=_opt_date(r["settlement_date"]), status=r["status"],
        linked_event_id=r["linked_event_id"] or None, flexibility=r["flexibility"],
        min_allowed=_opt_float(r["minimum_allowed_amount"]),
    )


def _request(r: dict[str, str]) -> Request:
    return Request(
        request_id=r["request_id"], user_id=r["user_id"],
        request_date=date.fromisoformat(r["request_date"]),
        request_type=r["request_type"], amount=float(r["requested_amount"]),
        amount_raw=r["requested_amount"],
        due=date.fromisoformat(r["desired_completion_date"]),
        allows_partial=r["allows_partial_payment"].strip().lower() == "true",
        text=r["request_text"],
    )


def _option(r: dict[str, str]) -> Option:
    return Option(
        option_id=r["payment_option_id"], request_id=r["request_id"],
        method=r["payment_method"], payment_amount=float(r["payment_amount"]),
        payment_amount_raw=r["payment_amount"], n=int(r["number_of_payments"]),
        first_date=date.fromisoformat(r["first_payment_date"]),
        freq_days=int(r["payment_frequency_days"] or 0),
        fee=float(r["financing_fee"] or 0), total=float(r["total_payable_amount"]),
    )


def _message(r: dict[str, str]) -> Message:
    return Message(
        message_id=r["message_id"], user_id=r["user_id"],
        request_id=r["request_id"] or None, related_event_id=r["related_event_id"] or None,
        sent_at=datetime.fromisoformat(r["sent_at"].replace("Z", "+00:00")),
        source_type=r["source_type"], text=r["message_text"],
    )


def _group(items: list, key: str) -> dict[str, list]:
    out: dict[str, list] = defaultdict(list)
    for it in items:
        out[getattr(it, key)].append(it)
    return dict(out)


def load_dataset(root: Path, split: Literal["eval", "samples"] = "eval") -> Dataset:
    """Load every participant file from `root` (the dataset/ directory)."""
    events = sorted((_event(r) for r in _rows(root / "financial_events.csv")),
                    key=lambda e: (e.event_date, e.event_id))
    req_file = "requests.csv" if split == "eval" else "sample_requests.csv"
    req_rows = _rows(root / req_file)
    images = [ImageRef(r["image_id"], r["user_id"], r["request_id"], r["related_event_id"],
                       root / "media" / "images" / f"{r['image_id']}.png")
              for r in _rows(root / "images.csv")]
    return Dataset(
        profiles={p.user_id: p for p in map(_profile, _rows(root / "financial_profiles.csv"))},
        events=_group(events, "user_id"),
        requests=[_request(r) for r in req_rows],
        samples=req_rows if split == "samples" else [],
        options=_group([_option(r) for r in _rows(root / "request_payment_options.csv")],
                       "request_id"),
        messages=_group(sorted((_message(r) for r in _rows(root / "messages.csv")),
                               key=lambda m: m.sent_at), "user_id"),
        images_by_event={i.related_event_id: i for i in images},
        rates=[Rate(date.fromisoformat(r["rate_date"]), r["from_currency"], r["to_currency"],
                    float(r["rate"])) for r in _rows(root / "exchange_rates.csv")],
    )
