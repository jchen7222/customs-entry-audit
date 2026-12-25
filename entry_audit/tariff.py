"""Choose the tariff rows that apply to a line, and check the rate book."""
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import combinations

from .model import DataError, Rate
from .money import cents


@dataclass(frozen=True)
class Charge:
    rate: Rate
    duty: Decimal

    def __str__(self) -> str:
        unit = "%" if self.rate.unit == "percent" else "/kg"
        return f"{self.rate.program} {self.rate.amount.normalize():f}{unit} = {self.duty}"


def in_force(rate: Rate, day: date) -> bool:
    return rate.valid_from <= day and (rate.valid_to is None or day <= rate.valid_to)


def pick(rates: list[Rate], importer: str, hs_code: str, origin: str,
         day: date) -> dict[tuple[str, str], Rate]:
    """One row per (kind, program): longest code first, then named origin over *."""
    chosen: dict[tuple[str, str], Rate] = {}

    def rank(rate: Rate) -> tuple[int, bool]:
        return len(rate.hs_prefix), rate.origin != "*"

    for rate in rates:
        if (rate.importer != importer or not hs_code.startswith(rate.hs_prefix)
                or rate.origin not in ("*", origin) or not in_force(rate, day)):
            continue
        key = (rate.kind, rate.program)
        held = chosen.get(key)
        if held and rank(held) == rank(rate):
            raise DataError(f"two {rate.program} rates for {hs_code} from {origin} on {day}")
        if held is None or rank(rate) > rank(held):
            chosen[key] = rate
    return chosen


def assess(rates: list[Rate], importer: str, hs_code: str, origin: str, day: date,
           value: Decimal, weight_kg: Decimal, certificate: bool,
           skip_program: str | None = None) -> list[Charge]:
    """Base duty (or the cheapest preference, with a certificate) plus additional duties."""
    found = pick(rates, importer, hs_code, origin, day)

    def charge(rate: Rate) -> Charge:
        raw = value * rate.amount / 100 if rate.unit == "percent" else weight_kg * rate.amount
        return Charge(rate, cents(raw))

    base = [charge(r) for (kind, _), r in found.items() if kind == "base"]
    if len(base) != 1:
        raise DataError(f"{len(base)} base rates for {hs_code} into {importer} on {day}")
    main = base[0]
    if certificate:
        preferences = [charge(r) for (kind, _), r in found.items() if kind == "preference"]
        main = min([main, *preferences], key=lambda c: c.duty)
    extra = [charge(r) for (kind, program), r in sorted(found.items(), key=lambda x: x[0])
             if kind == "additional" and program != skip_program]
    return [main, *extra]


def problems(rates: list[Rate]) -> list[str]:
    """Overlaps, reversed dates and gaps between versions of the same rate."""
    found = []
    groups: dict[tuple, list[Rate]] = {}
    for rate in rates:
        key = (rate.importer, rate.hs_prefix, rate.origin, rate.kind, rate.program)
        groups.setdefault(key, []).append(rate)
        if rate.valid_to and rate.valid_to < rate.valid_from:
            found.append(f"{' '.join(key)}: ends {rate.valid_to} before it starts")
    for key, versions in groups.items():
        name = " ".join(key)
        versions.sort(key=lambda r: r.valid_from)
        for a, b in combinations(versions, 2):
            if a.valid_to is None or b.valid_from <= a.valid_to:
                found.append(f"{name}: versions from {a.valid_from} and {b.valid_from} overlap")
        for a, b in zip(versions, versions[1:]):
            if a.valid_to and b.valid_from > a.valid_to + timedelta(days=1):
                found.append(f"{name}: no rate between {a.valid_to} and {b.valid_from}")
    return found
