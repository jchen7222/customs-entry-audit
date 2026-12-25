# customs-entry-audit

Recalculates import duty and landed cost for each shipment line, then compares the result
with the customs entries that were filed. When a filed duty is wrong, it looks for the
mistake that would produce exactly that figure.

All data in this repository is invented: countries, currencies, tariff codes, rates,
treaties and shipments. It is not a source of real tariff rates and not customs advice.

## Try it

Python 3.11 or later, no other packages.

```
python -m entry_audit check                                   # overlaps and gaps in the rate book
python -m entry_audit cost                                    # value, duty, tax, landed cost
python -m entry_audit audit                                   # filed entries against the recalculation
python -m entry_audit what-if SH-01 1 --origin XD --certificate yes
```

Part of the audit of the sample data:

| Line | Finding | Filed minus expected | Detail |
|---|---|---|---|
| SH-02/1 | DUTY | 151.63 | a preference was available but not claimed |
| SH-02/2 | DUTY | 20.75 | a rate no longer in force on the entry date was used |
| SH-03/2 | VALUE | 16.00 | filed 6250.00, expected 5850.00 |
| SH-04/1 | DUTY | -328.32 | a preference was claimed without an origin certificate |
| SH-06/1 | CANNOT_CHECK | | no base rate for the code |

A negative amount is underpaid duty, a positive one is overpaid.

## How it calculates

- **Customs value.** Each importing country values goods on a FOB or CIF basis. Origin
  haulage, freight and insurance are added to or taken out of the invoice price, depending
  on the Incoterm (EXW, FOB, CFR or CIF). Shipment charges are split by weight, and the
  parts always add up to the total.
- **Choosing a rate.** The rate must be in force on the entry date. The longest matching
  tariff code wins, then a named origin over "any origin".
- **Combining rates.** There is one base duty. An origin certificate allows a lower
  preferential rate instead. Additional duties are added on top. Rates are a percentage of
  value or an amount per kilogram.
- **Missing data.** A missing tariff or exchange rate stops that line with a reason. It is
  never treated as zero.

## How it explains a wrong duty

The audit repeats the calculation with one mistake at a time: a preference missed or wrongly
claimed, one additional duty left out, or a rate from before or after the entry date. If the
result equals the filed duty to the cent, that is reported as a possible cause. When two
mistakes give the same figure, both are listed. When none does, it says so.

## Limits

- It explains single mistakes, not combinations of several.
- Real customs valuation has more adjustments (royalties, assists, related-party sales), and
  real tariffs have quotas, compound rates and exclusions. None of these are covered.
- `sample/entries.csv` is made by `python -m scripts.make_entries`, which plants known
  mistakes. Finding them shows that the program works on this sample. It is not an accuracy
  figure for real entries.

## Use your own data

Copy `sample/`, replace the CSV files and pass `--data your_folder`. Keep real shipment data
out of public repositories.

## Tests

```
pip install pytest
python -m pytest
```

Expected amounts in the tests were worked out separately, not copied from the program's output.

## License

[PolyForm Noncommercial 1.0.0](LICENSE). Noncommercial use is allowed; commercial use needs
separate permission.
