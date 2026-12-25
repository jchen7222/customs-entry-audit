"""Input records and their CSV readers."""
import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path


class DataError(Exception):
    """The inputs do not support an answer. Never replaced by a zero."""


@dataclass(frozen=True)
class Country:
    code: str
    currency: str
    value_basis: str  # FOB or CIF
    import_tax: Decimal  # percent of customs value plus duty


@dataclass(frozen=True)
class Rate:
    importer: str
    hs_prefix: str
    origin: str  # country code, or * for any
    kind: str  # base, preference or additional
    program: str
    unit: str  # percent, or per_kg in the importer's currency
    amount: Decimal
    valid_from: date
    valid_to: date | None  # last day included


@dataclass(frozen=True)
class Shipment:
    shipment_id: str
    importer: str
    entry_date: date
    incoterm: str
    currency: str
    origin_haulage: Decimal
    freight: Decimal
    insurance: Decimal


@dataclass(frozen=True)
class Line:
    shipment_id: str
    line_no: int
    description: str
    hs_code: str
    origin: str
    price: Decimal
    weight_kg: Decimal
    has_certificate: bool


@dataclass(frozen=True)
class Entry:
    shipment_id: str
    line_no: int
    hs_code: str
    customs_value: Decimal
    duty: Decimal


@dataclass
class Book:
    countries: dict[str, Country]
    rates: list[Rate]
    fx: dict[tuple[str, str], list[tuple[date, Decimal]]]
    shipments: dict[str, Shipment]
    lines: dict[str, list[Line]]
    entries: dict[tuple[str, int], Entry]


def _rows(path: Path, build):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for number, row in enumerate(csv.DictReader(handle), start=2):
            row = {key: (value or "").strip() for key, value in row.items() if key}
            try:
                yield build(row)
            except (KeyError, ValueError, InvalidOperation) as error:
                raise DataError(f"{path.name} row {number}: {error!r}") from error


def _number(text: str) -> Decimal:
    value = Decimal(text)
    if not value.is_finite() or value < 0:
        raise ValueError(f"expected a non-negative number, got {text!r}")
    return value


def _choice(text: str, allowed: tuple[str, ...]) -> str:
    if text not in allowed:
        raise ValueError(f"expected one of {', '.join(allowed)}, got {text!r}")
    return text


def _hs(text: str) -> str:
    code = text.replace(".", "")
    if not code.isdigit():
        raise ValueError(f"not a tariff code: {text!r}")
    return code


def _index(records, key, what: str) -> dict:
    result = {}
    for record in records:
        if key(record) in result:
            raise DataError(f"duplicate {what}: {key(record)}")
        result[key(record)] = record
    return result


def load(folder: Path) -> Book:
    countries = _rows(folder / "countries.csv", lambda r: Country(
        r["code"], r["currency"], _choice(r["value_basis"], ("FOB", "CIF")),
        _number(r["import_tax_percent"])))
    rates = _rows(folder / "rates.csv", lambda r: Rate(
        r["importer"], _hs(r["hs_prefix"]), r["origin"],
        _choice(r["kind"], ("base", "preference", "additional")), r["program"],
        _choice(r["unit"], ("percent", "per_kg")), _number(r["amount"]),
        date.fromisoformat(r["valid_from"]),
        date.fromisoformat(r["valid_to"]) if r["valid_to"] else None))
    shipments = _rows(folder / "shipments.csv", lambda r: Shipment(
        r["shipment_id"], r["importer"], date.fromisoformat(r["entry_date"]),
        _choice(r["incoterm"], ("EXW", "FOB", "CFR", "CIF")), r["currency"],
        _number(r["origin_haulage"]), _number(r["freight"]), _number(r["insurance"])))
    lines = _index(_rows(folder / "lines.csv", lambda r: Line(
        r["shipment_id"], int(r["line_no"]), r["description"], _hs(r["hs_code"]),
        r["origin"], _number(r["price"]), _number(r["weight_kg"]),
        _choice(r["origin_certificate"], ("yes", "no")) == "yes")),
        lambda x: (x.shipment_id, x.line_no), "shipment line")
    entries = _rows(folder / "entries.csv", lambda r: Entry(
        r["shipment_id"], int(r["line_no"]), _hs(r["hs_code"]),
        _number(r["customs_value"]), _number(r["duty"])))

    fx = defaultdict(list)
    for pair, start, rate in _rows(folder / "fx.csv", lambda r: (
            (r["from"], r["to"]), date.fromisoformat(r["valid_from"]), _number(r["rate"]))):
        if any(start == known for known, _ in fx[pair]):
            raise DataError(f"two exchange rates for {pair[0]}/{pair[1]} on {start}")
        fx[pair].append((start, rate))

    book = Book(
        countries=_index(countries, lambda x: x.code, "country"),
        rates=list(rates),
        fx={pair: sorted(rows) for pair, rows in fx.items()},
        shipments=_index(shipments, lambda x: x.shipment_id, "shipment"),
        lines=defaultdict(list),
        entries=_index(entries, lambda x: (x.shipment_id, x.line_no), "entry line"),
    )
    for line in lines.values():
        if line.shipment_id not in book.shipments:
            raise DataError(f"line refers to unknown shipment {line.shipment_id}")
        book.lines[line.shipment_id].append(line)
    for shipment in book.shipments.values():
        if shipment.importer not in book.countries:
            raise DataError(f"{shipment.shipment_id}: unknown importer {shipment.importer}")
    return book
