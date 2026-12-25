"""Expected amounts below were worked out separately from the sample CSV files."""
import shutil
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from entry_audit.audit import audit
from entry_audit.cli import main
from entry_audit.landed import calculate, what_if
from entry_audit.model import DataError, load
from entry_audit.money import allocate
from entry_audit.tariff import assess, problems

SAMPLE = Path(__file__).parents[1] / "sample"


@pytest.fixture
def book():
    return load(SAMPLE)


@pytest.fixture
def folder(tmp_path):
    return Path(shutil.copytree(SAMPLE, tmp_path / "data"))


def result(book, shipment_id, line_no):
    line = next(x for x in book.lines[shipment_id] if x.line_no == line_no)
    return calculate(book, book.shipments[shipment_id], line)


def test_cif_value_stacked_duties_and_landed_cost(book):
    # Goods 8000 + 3/5 of freight 1000 and insurance 50 = 8630, at 0.5 = 4315.
    # Duty 8% (345.20) + 15% (647.25) = 992.45. Tax 10% of 5307.45 = 530.75 (half up).
    r = result(book, "SH-01", 1)
    assert (r.customs_value, r.duty, r.import_tax) == (D("4315.00"), D("992.45"), D("530.75"))
    assert r.landed_cost == D("5838.20")


def test_longer_code_beats_shorter_code(book):
    # 990120 at 12% replaces 9901 at 8%; the safeguard still adds 15%.
    assert [c.rate.amount for c in result(book, "SH-01", 2).charges] == [D(12), D(15)]


def test_fob_value_removes_freight_and_insurance_from_a_cif_price(book):
    # 7000 - 2/3 of 900 - 2/3 of 60 = 6360, at 1.25 = 7950. Anti-dumping 22.4% = 1780.80.
    r = result(book, "SH-03", 1)
    assert (r.customs_value, r.duty) == (D("7950.00"), D("1780.80"))
    # Freight is outside the customs value but still part of what the goods cost.
    assert r.landed_cost == D("8750.00") + D("1780.80")


def test_fob_value_adds_haulage_to_an_exw_price(book):
    assert result(book, "SH-04", 1).customs_value == D("3648.00")  # (3000 + 40) * 1.2


def test_duty_by_weight(book):
    assert result(book, "SH-05", 1).duty == D("162.00")  # 360 kg * 0.45


@pytest.mark.parametrize("day, percent", [("2030-06-30", D(8)), ("2030-07-01", D("6.5"))])
def test_rate_changes_on_the_right_day(book, day, percent):
    charges = assess(book.rates, "XA", "99013000", "XE", date.fromisoformat(day),
                     D(100), D(1), False)
    assert [c.rate.amount for c in charges] == [percent]


def test_preference_needs_a_certificate(book):
    def programs(certificate):
        return [c.rate.program for c in assess(book.rates, "XA", "99011000", "XD",
                                               date(2030, 7, 2), D(100), D(1), certificate)]
    assert programs(True) == ["TREATY-AD"]
    assert programs(False) == ["STANDARD"]


def test_allocation_keeps_every_cent():
    assert allocate(D("100.00"), [D(1)] * 3) == [D("33.34"), D("33.33"), D("33.33")]
    assert sum(allocate(D("0.05"), [D(7), D(1), D(5), D(3)])) == D("0.05")
    with pytest.raises(ValueError):
        allocate(D(1), [D(0)])


def test_audit_finds_exactly_the_planted_mistakes(book):
    found = [(f.shipment_id, f.line_no, f.kind) for f in audit(book)]
    assert found == [
        ("SH-01", 1, "DUTY"), ("SH-01", 2, "CODE"), ("SH-02", 1, "DUTY"), ("SH-02", 2, "DUTY"),
        ("SH-03", 2, "VALUE"), ("SH-04", 1, "DUTY"), ("SH-05", 2, "NOT_FILED"),
        ("SH-06", 1, "CANNOT_CHECK"), ("SH-99", 1, "NO_SHIPMENT")]


def test_audit_names_the_cause(book):
    detail = {(f.shipment_id, f.line_no): f.detail for f in audit(book)}
    # The March rates had no safeguard yet, so both explanations fit and both are given.
    assert detail["SH-01", 1] == ("additional duty SAFEGUARD was left out or "
                                  "a rate no longer in force on the entry date was used")
    assert detail["SH-02", 1] == "a preference was available but not claimed"
    assert detail["SH-02", 2] == "a rate no longer in force on the entry date was used"
    assert detail["SH-04", 1] == "a preference was claimed without an origin certificate"


def test_audit_signs_show_who_is_owed(book):
    effect = {(f.shipment_id, f.line_no): f.duty_effect for f in audit(book)}
    assert effect["SH-01", 1] == D("-647.25")  # underpaid
    assert effect["SH-02", 1] > 0  # overpaid
    assert effect["SH-06", 1] is None  # unknown, not zero


def test_unexplained_duty_is_reported_as_such(folder):
    path = folder / "entries.csv"
    path.write_text(path.read_text().replace(",162.00", ",163.37"))
    finding = next(f for f in audit(load(folder)) if (f.shipment_id, f.line_no) == ("SH-05", 1))
    assert finding.detail == "no single known mistake gives the filed duty"
    assert finding.duty_effect == D("1.37")


def test_missing_rate_and_exchange_rate_are_errors(book):
    with pytest.raises(DataError, match="0 base rates"):
        result(book, "SH-06", 1)
    with pytest.raises(DataError, match="exchange rate"):
        what_if(book, "SH-01", 1, day=date(2029, 12, 31))


def test_what_if_drops_a_certificate_for_another_origin(book):
    before, after = what_if(book, "SH-02", 1, origin="XE")
    assert before.charges[0].rate.program == "TREATY-AD"
    assert after.charges[0].rate.program == "STANDARD"


def test_rate_book_check(book, folder, capsys):
    assert problems(book.rates) == []
    path = folder / "rates.csv"
    path.write_text(path.read_text().replace("2030-06-30", "2030-07-05"))
    assert "overlap" in problems(load(folder).rates)[0]
    path.write_text(path.read_text().replace("2030-07-05", "2030-06-20"))
    assert "no rate between" in problems(load(folder).rates)[0]
    assert main(["--data", str(folder), "check"]) == 1


def test_bad_input_names_the_file_and_row(folder, capsys):
    path = folder / "lines.csv"
    path.write_text(path.read_text().replace("8000.00", "eight"))
    assert main(["--data", str(folder), "audit"]) == 2
    assert "lines.csv row 2" in capsys.readouterr().err


def test_cli_writes_the_audit(tmp_path, capsys):
    out = tmp_path / "audit.csv"
    assert main(["--data", str(SAMPLE), "audit", "--out", str(out)]) == 0
    assert len(out.read_text().splitlines()) == 10
    assert "underpaid" in capsys.readouterr().err
