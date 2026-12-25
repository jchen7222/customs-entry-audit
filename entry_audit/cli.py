import argparse
import csv
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from .audit import audit
from .landed import calculate, what_if
from .model import DataError, load
from .tariff import problems


def _write(rows: list[list], out: Path | None) -> None:
    if out is None:
        csv.writer(sys.stdout, lineterminator="\n").writerows(rows)
        return
    with out.open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle, lineterminator="\n").writerows(rows)
    print(f"wrote {len(rows) - 1} rows to {out}")


def run(args) -> int:
    book = load(args.data)
    if args.command == "check":
        found = problems(book.rates)
        print("\n".join(found) or f"{len(book.rates)} rates, no overlaps or gaps")
        return 1 if found else 0

    if args.command == "cost":
        rows = [["shipment", "line", "customs_value", "duty", "import_tax", "landed_cost", "how"]]
        failed = 0
        for shipment in book.shipments.values():
            for line in book.lines.get(shipment.shipment_id, []):
                head = [shipment.shipment_id, line.line_no]
                try:
                    r = calculate(book, shipment, line)
                except DataError as error:
                    failed = 1
                    rows.append([*head, "", "", "", "", f"NOT CALCULATED: {error}"])
                    continue
                rows.append([*head, r.customs_value, r.duty, r.import_tax, r.landed_cost,
                             "; ".join(map(str, r.charges))])
        _write(rows, args.out)
        return failed

    if args.command == "audit":
        findings = audit(book, args.tolerance)
        _write([["shipment", "line", "finding", "duty_filed_minus_expected", "detail"]] + [
            [f.shipment_id, f.line_no, f.kind, "" if f.duty_effect is None else f.duty_effect,
             f.detail] for f in findings], args.out)
        totals: dict[str, list[Decimal]] = {}
        for f in findings:
            if f.duty_effect is not None:
                shipment = book.shipments[f.shipment_id]
                currency = book.countries[shipment.importer].currency
                totals.setdefault(currency, []).append(f.duty_effect)
        for currency, effects in sorted(totals.items()):
            under = -sum((x for x in effects if x < 0), Decimal(0))
            over = sum((x for x in effects if x > 0), Decimal(0))
            print(f"{currency}: underpaid {under}, overpaid {over}", file=sys.stderr)
        return 0

    certificate = None if args.certificate is None else args.certificate == "yes"
    now, then = what_if(book, args.shipment, args.line, args.origin, args.date, certificate)
    for name, r in (("as shipped", now), ("changed", then)):
        print(f"{name:10}  duty {r.duty:>10}  landed cost {r.landed_cost:>10}  "
              f"({'; '.join(map(str, r.charges))})")
    print(f"difference in landed cost: {then.landed_cost - now.landed_cost:+}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="entry_audit", description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("sample"), help="folder of CSV files")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="look for overlaps and gaps in the rate book")
    cost = commands.add_parser("cost", help="customs value, duty, tax and landed cost")
    review = commands.add_parser("audit", help="compare filed entries with the recalculation")
    review.add_argument("--tolerance", type=Decimal, default=Decimal("0.01"))
    for command in (cost, review):
        command.add_argument("--out", type=Path, help="CSV file to write (default: screen)")
    change = commands.add_parser("what-if", help="another origin, entry date or certificate")
    change.add_argument("shipment")
    change.add_argument("line", type=int)
    change.add_argument("--origin")
    change.add_argument("--date", type=date.fromisoformat)
    change.add_argument("--certificate", choices=("yes", "no"))
    try:
        return run(parser.parse_args(argv))
    except (DataError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
