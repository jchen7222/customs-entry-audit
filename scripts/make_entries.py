"""Write sample/entries.csv: correct entries with known mistakes planted in them."""
import csv
from decimal import Decimal
from pathlib import Path

from entry_audit.landed import calculate
from entry_audit.model import DataError, load
from entry_audit.money import cents

SAMPLE = Path(__file__).parents[1] / "sample"

# (shipment, line): function from the correct (code, value, duty) to the filed one
PLANTED = {
    ("SH-01", 1): lambda c, v, d: (c, v, cents(v * Decimal("0.08"))),  # safeguard left out
    ("SH-01", 2): lambda c, v, d: ("99013000", v, cents(v * Decimal("0.23"))),  # wrong code
    ("SH-02", 1): lambda c, v, d: (c, v, cents(v * Decimal("0.065"))),  # treaty not claimed
    ("SH-02", 2): lambda c, v, d: (c, v, cents(v * Decimal("0.08"))),  # June rate in July
    ("SH-03", 2): lambda c, v, d: (c, Decimal("6250.00"), Decimal("250.00")),  # CIF, not FOB
    ("SH-04", 1): lambda c, v, d: (c, v, Decimal("0.00")),  # treaty without certificate
    ("SH-05", 2): None,  # never filed
}


def main() -> None:
    path = SAMPLE / "entries.csv"
    header = "shipment_id,line_no,hs_code,customs_value,duty\n"
    path.write_text(header, encoding="utf-8")
    book = load(SAMPLE)
    rows = []
    for shipment in book.shipments.values():
        for line in book.lines[shipment.shipment_id]:
            key = (shipment.shipment_id, line.line_no)
            try:
                r = calculate(book, shipment, line)
            except DataError:  # no rate in the book: filed with a guess
                rows.append([*key, line.hs_code, "840.00", "0.00"])
                continue
            plant = PLANTED.get(key, lambda c, v, d: (c, v, d))
            if plant:
                rows.append([*key, *plant(line.hs_code, r.customs_value, r.duty)])
    rows.append(["SH-99", 1, "99011000", "500.00", "20.00"])  # nothing shipped
    with path.open("a", encoding="utf-8", newline="") as handle:
        csv.writer(handle, lineterminator="\n").writerows(rows)


if __name__ == "__main__":
    main()
