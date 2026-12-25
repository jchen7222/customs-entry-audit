"""Customs value, duty, import tax and landed cost for each shipment line."""
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from .model import Book, DataError, Line, Shipment
from .money import allocate, cents
from .tariff import Charge, assess

CHARGES = ("origin_haulage", "freight", "insurance")
# Which charges the invoice price already contains, and which the customs value must contain.
IN_PRICE = {"EXW": 0, "FOB": 1, "CFR": 2, "CIF": 3}
IN_VALUE = {"FOB": 1, "CIF": 3}


@dataclass(frozen=True)
class Result:
    line: Line
    customs_value: Decimal
    charges: list[Charge]
    import_tax: Decimal
    landed_cost: Decimal

    @property
    def duty(self) -> Decimal:
        return sum((c.duty for c in self.charges), Decimal(0))


def exchange_rate(book: Book, source: str, target: str, day: date) -> Decimal:
    if source == target:
        return Decimal(1)
    usable = [rate for start, rate in book.fx.get((source, target), []) if start <= day]
    if not usable:
        raise DataError(f"no {source}/{target} exchange rate on or before {day}")
    return usable[-1]


def customs_values(book: Book, shipment: Shipment) -> dict[int, tuple[Decimal, Decimal]]:
    """Line number -> (customs value, delivered cost before duty), in importer currency."""
    country = book.countries[shipment.importer]
    lines = book.lines.get(shipment.shipment_id, [])
    if not lines:
        raise DataError(f"{shipment.shipment_id} has no lines")
    fx = exchange_rate(book, shipment.currency, country.currency, shipment.entry_date)
    try:
        shares = [allocate(getattr(shipment, name), [x.weight_kg for x in lines])
                  for name in CHARGES]
    except ValueError as error:
        raise DataError(f"{shipment.shipment_id}: {error}") from error
    result = {}
    for i, line in enumerate(lines):
        charges = [share[i] for share in shares]
        bare = line.price - sum(charges[:IN_PRICE[shipment.incoterm]])
        if bare < 0:
            raise DataError(f"{shipment.shipment_id}/{line.line_no}: charges exceed the price")
        value = bare + sum(charges[:IN_VALUE[country.value_basis]])
        result[line.line_no] = cents(value * fx), cents((bare + sum(charges)) * fx)
    return result


def calculate(book: Book, shipment: Shipment, line: Line) -> Result:
    country = book.countries[shipment.importer]
    value, delivered = customs_values(book, shipment)[line.line_no]
    charges = assess(book.rates, shipment.importer, line.hs_code, line.origin,
                     shipment.entry_date, value, line.weight_kg, line.has_certificate)
    duty = sum((c.duty for c in charges), Decimal(0))
    tax = cents((value + duty) * country.import_tax / 100)
    return Result(line, value, charges, tax, delivered + duty + tax)


def what_if(book: Book, shipment_id: str, line_no: int, origin: str | None = None,
            day: date | None = None, certificate: bool | None = None) -> tuple[Result, Result]:
    """The same line as it is, and with another origin, entry date or certificate."""
    shipment = book.shipments.get(shipment_id)
    line = next((x for x in book.lines.get(shipment_id, []) if x.line_no == line_no), None)
    if shipment is None or line is None:
        raise DataError(f"no line {shipment_id}/{line_no}")
    # A certificate proves one origin, so it does not carry over to another.
    if certificate is None:
        certificate = line.has_certificate and origin in (None, line.origin)
    changed = replace(line, origin=origin or line.origin, has_certificate=certificate)
    moved = replace(shipment, entry_date=day or shipment.entry_date)
    return calculate(book, shipment, line), calculate(book, moved, changed)
