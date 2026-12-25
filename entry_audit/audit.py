"""Compare filed entries with the recalculation and explain each difference."""
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from .landed import calculate
from .model import Book, DataError, Entry, Line, Shipment
from .tariff import assess, pick


@dataclass(frozen=True)
class Finding:
    shipment_id: str
    line_no: int
    kind: str
    duty_effect: Decimal | None  # filed minus expected: negative means underpaid
    detail: str


def explain_duty(book: Book, shipment: Shipment, line: Line, entry: Entry) -> list[str]:
    """Single mistakes that reproduce the filed duty to the cent.

    Tested on the filed code and value, so a value or code error is not blamed twice.
    """
    def duty(day=shipment.entry_date, certificate=line.has_certificate, skip=None):
        try:
            charges = assess(book.rates, shipment.importer, entry.hs_code, line.origin, day,
                             entry.customs_value, line.weight_kg, certificate, skip)
        except DataError:
            return None
        return sum((c.duty for c in charges), Decimal(0))

    if duty() == entry.duty:
        return []
    causes = []
    if duty(certificate=not line.has_certificate) == entry.duty:
        causes.append("a preference was available but not claimed" if line.has_certificate
                      else "a preference was claimed without an origin certificate")
    current = pick(book.rates, shipment.importer, entry.hs_code, line.origin, shipment.entry_date)
    for kind, program in sorted(current):
        if kind == "additional" and duty(skip=program) == entry.duty:
            causes.append(f"additional duty {program} was left out")
    boundaries = {r.valid_from for r in book.rates} | {
        r.valid_to + timedelta(days=1) for r in book.rates if r.valid_to}
    earlier = [d - timedelta(days=1) for d in boundaries if d <= shipment.entry_date]
    later = [d for d in boundaries if d > shipment.entry_date]
    if any(duty(day=d) == entry.duty for d in earlier):
        causes.append("a rate no longer in force on the entry date was used")
    if any(duty(day=d) == entry.duty for d in later):
        causes.append("a rate not yet in force on the entry date was used")
    return causes or ["no single known mistake gives the filed duty"]


def audit(book: Book, tolerance: Decimal = Decimal("0.01")) -> list[Finding]:
    findings = []
    known = set()
    for shipment in book.shipments.values():
        lines = book.lines.get(shipment.shipment_id, [])
        if not lines:
            findings.append(Finding(shipment.shipment_id, 0, "CANNOT_CHECK", None,
                                    "shipment has no lines"))
        for line in lines:
            key = (shipment.shipment_id, line.line_no)
            known.add(key)

            def add(kind, effect, detail, key=key):
                findings.append(Finding(*key, kind, effect, detail))

            entry = book.entries.get(key)
            try:
                expected = calculate(book, shipment, line)
            except DataError as error:
                add("CANNOT_CHECK", None, str(error))
                continue
            if entry is None:
                add("NOT_FILED", -expected.duty, f"expected duty {expected.duty}")
                continue
            effect = entry.duty - expected.duty
            reasons = []
            if entry.hs_code != line.hs_code:
                reasons.append(("CODE", f"filed {entry.hs_code}, product is {line.hs_code}"))
            if abs(entry.customs_value - expected.customs_value) > tolerance:
                reasons.append(("VALUE", f"filed {entry.customs_value}, "
                                         f"expected {expected.customs_value}"))
            causes = explain_duty(book, shipment, line, entry)
            if causes and (reasons or abs(effect) > tolerance):
                reasons.append(("DUTY", " or ".join(causes)))
            # One effect per line, on its first finding, so totals never count it twice.
            for i, (kind, detail) in enumerate(reasons):
                add(kind, effect if i == 0 else None, detail)
    for key in sorted(book.entries.keys() - known):
        findings.append(Finding(*key, "NO_SHIPMENT", None, "filed entry has no shipment line"))
    return findings
