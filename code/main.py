"""Buy or Wait? entry point.

    python code/main.py                     # eval requests -> output.csv at the repo root
    python code/main.py --split samples     # 25 samples -> code/evaluation/sample_predictions.csv
    python code/main.py --variant var=mean90,window=rolling
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

CODE = Path(__file__).resolve().parent
ROOT = CODE.parent
sys.path.insert(0, str(CODE))

from buyorwait.data import load_dataset  # noqa: E402
from buyorwait.forecast import ForecastConfig  # noqa: E402
from buyorwait.output import write_rows  # noqa: E402
from buyorwait.pipeline import run  # noqa: E402

VARIANT_KEYS = {"salary": "salary_mode", "var": "variable_method", "pending": "pending_mode",
                "window": "window"}


def parse_variant(spec: str | None) -> ForecastConfig:
    if not spec:
        return ForecastConfig()
    kw = {}
    for part in spec.split(","):
        k, v = part.split("=")
        kw[VARIANT_KEYS[k.strip()]] = v.strip()
    return ForecastConfig(**kw)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Buy or Wait? financial decision agent")
    ap.add_argument("--split", choices=["eval", "samples"], default="eval")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--variant", help="e.g. salary=projected,var=max3,pending=reserve,window=fixed")
    ap.add_argument("--no-evidence", action="store_true", help="skip messages/images (no LLM)")
    a = ap.parse_args(argv)
    ds = load_dataset(ROOT / "dataset", split=a.split)
    out = a.out or (ROOT / "output.csv" if a.split == "eval" else
                    CODE / "evaluation" / "sample_predictions.csv")
    rows = run(ds, parse_variant(a.variant), evidence=None)
    write_rows(rows, out)
    print(f"wrote {len(rows)} rows to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
