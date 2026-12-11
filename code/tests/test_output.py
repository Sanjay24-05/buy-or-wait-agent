from pathlib import Path

from buyorwait.output import COLUMNS, OutputRow, format_amount, format_plan_amount, write_rows


def test_format_amount() -> None:
    assert format_amount(25256.0) == "25256"
    assert format_amount(603.30) == "603.3"
    assert format_amount(17229139.2) == "17229139.2"
    assert format_amount(87170.56) == "87170.56"
    assert format_amount(0.0) == "0"
    assert format_amount(12510645.004) == "12510645"


def test_format_plan_amount() -> None:
    assert format_plan_amount(620.4) == "620.40"
    assert format_plan_amount(25256.0) == "25256"
    assert format_plan_amount(3246.1) == "3246.10"
    assert format_plan_amount(15952906.67) == "15952906.67"


def test_write_rows_header_and_order(tmp_path: Path) -> None:
    rows = [OutputRow("request_27", "1", "not_affordable", "not_recommended", "none", "", "none", "x, y"),
            OutputRow("request_26", "2", "not_affordable", "not_recommended", "none", "", "none", "z")]
    out = tmp_path / "o.csv"
    write_rows(rows, out)
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0] == ",".join(COLUMNS)
    assert lines[1].startswith("request_27,1,") and lines[1].endswith('"x, y"')
    assert lines[2].startswith("request_26,")
