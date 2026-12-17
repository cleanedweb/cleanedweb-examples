#!/usr/bin/env python3
"""Used-car deal finder: filter listings and rank the ones priced well below comparable cars.

Sources (published catalog APIs; a run is charged per record delivered):
  willhaben       willhaben.at used cars (Austria, EUR)
  autotrader-nz   Auto Trader NZ used cars (New Zealand, NZD)

    python deal_finder.py --list-makes                      # reads the API's contract.json: no key, free
    export CLEANEDWEB_API_KEY=...
    python deal_finder.py --make VW --min-year 2016 --max-price 20000 --max-items 100
    python deal_finder.py --source autotrader-nz --make Toyota --max-price 15000 --max-items 100

    python deal_finder.py --sample                          # offline demo on synthetic records, no key, no charge

A "deal" is a car priced at least --min-discount percent below the median price of comparable listings in
the same run (same make and model, model year within 3 years, at least 3 comparables). It is a screening
aid on a bounded sample of one website, not a valuation.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
from pathlib import Path
from typing import Any

from cw_http import CleanedWeb, CleanedWebError, clean_text, input_values

WILLHABEN = {"slug": "willhaben-used-cars-api", "api_id": "generated_486617b4e6c969c46592f0eb"}
AUTOTRADER_NZ = {"slug": "autotrader-co-nz-listing-search-api", "api_id": "generated_68c6d8ca6fc34ef0f5b174f7"}

KM_PER_MILE = 1.609344


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    digits = re.sub(r"[^\d.]", "", str(value).replace(",", ""))
    try:
        return float(digits)
    except ValueError:
        return None


def _block(r: dict, key: str) -> dict:
    value = r.get(key)
    return value if isinstance(value, dict) else {}


def _group(make: Any, model: Any, title: Any) -> str:
    """Comparable group: make and model; without them, the first two words of the title ("VW Golf ...")."""
    if make and model:
        return f"{make} {model}".strip().lower()
    words = re.sub(r"^\d{4}\s+", "", re.sub(r"\s+", " ", str(title or "")).strip()).split()
    return " ".join(words[:2]).lower()


def normalize_willhaben(r: dict) -> dict:
    """willhaben records are nested: `vehicle` (make, model, year, mileage in km, fuel, transmission),
    `price.amount` and `price.currency`, `location.name` (town) and `location.district`."""
    vehicle, price, location = _block(r, "vehicle"), _block(r, "price"), _block(r, "location")
    town, district = location.get("name"), location.get("district")
    place = ", ".join(str(p) for p in dict.fromkeys((town, district)) if p)  # "Vorchdorf, Gmunden"; once if equal
    return {
        "title": r.get("title"), "price": _num(price.get("amount")), "currency": price.get("currency") or "EUR",
        "year": _num(vehicle.get("year")), "mileage": _num(vehicle.get("mileage")), "unit": "km",
        "fuel": vehicle.get("fuel"), "transmission": vehicle.get("transmission"),
        "group": _group(vehicle.get("make"), vehicle.get("model"), r.get("title")),
        "location": place or None, "url": r.get("url"),
    }


def normalize_autotrader_nz(r: dict) -> dict:
    """Auto Trader NZ records are nested: `vehicle` (make, model, year, odometer_reading with odometer_unit,
    fuel_type_1, transmission), `price.amount` (NZD; the record carries no currency), `location.area/region`."""
    vehicle, price, location = _block(r, "vehicle"), _block(r, "price"), _block(r, "location")
    mileage = _num(vehicle.get("odometer_reading"))
    if mileage is not None and str(vehicle.get("odometer_unit") or "km").lower().startswith("mi"):
        mileage = round(mileage * KM_PER_MILE)
    place = ", ".join(str(p) for p in (location.get("area"), location.get("region")) if p)
    return {
        "title": r.get("title"), "price": _num(price.get("amount")), "currency": price.get("currency") or "NZD",
        "year": _num(vehicle.get("year")), "mileage": mileage, "unit": "km",
        "fuel": vehicle.get("fuel_type_1"), "transmission": vehicle.get("transmission"),
        "group": _group(vehicle.get("make"), vehicle.get("model"), r.get("title")),
        "location": place or None, "url": r.get("url"),
    }


SOURCES = {"willhaben": (WILLHABEN, normalize_willhaben), "autotrader-nz": (AUTOTRADER_NZ, normalize_autotrader_nz)}


def passes(car: dict, f: argparse.Namespace) -> bool:
    """Client-side filters. A car with no value for a filtered field is dropped, never assumed to pass."""
    if car["price"] is None or car["price"] <= 0 or not car["url"]:
        return False
    if f.min_year and (car["year"] is None or car["year"] < f.min_year):
        return False
    if f.max_price and car["price"] > f.max_price:
        return False
    if getattr(f, "min_price", None) and car["price"] < f.min_price:
        return False
    if f.max_mileage and (car["mileage"] is None or car["mileage"] > f.max_mileage):
        return False
    if f.fuel and f.fuel.lower() not in str(car["fuel"] or "").lower():
        return False
    if f.transmission and f.transmission.lower() not in str(car["transmission"] or "").lower():
        return False
    if f.keyword and not all(k.lower() in f"{car['title']} {car['group']}".lower() for k in f.keyword):
        return False
    return True


def score_deals(cars: list[dict], min_comparables: int = 3, year_window: int = 3) -> list[dict]:
    """Add `median` and `discount` (percent below the median of comparable cars) to each car that has comparables."""
    out = []
    for car in cars:
        peers = [
            c["price"] for c in cars
            if c is not car and c["group"] == car["group"] and c["group"]
            and (car["year"] is None or c["year"] is None or abs(c["year"] - car["year"]) <= year_window)
        ]
        if len(peers) + 1 >= min_comparables:
            median = statistics.median(peers + [car["price"]])
            out.append({**car, "median": median, "discount": (median - car["price"]) / median * 100, "comparables": len(peers) + 1})
        else:
            out.append({**car, "median": None, "discount": None, "comparables": len(peers) + 1})
    return out


def rank(cars: list[dict], min_discount: float) -> list[dict]:
    scored = [c for c in score_deals(cars) if c["discount"] is not None and c["discount"] >= min_discount]
    return sorted(scored, key=lambda c: -c["discount"])


def print_table(rows: list[dict], limit: int = 20) -> None:
    print(f"{'off%':>5}  {'price':>9}  {'year':>4}  {'mileage':>10}  {'cmp':>3}  car")
    for c in rows[:limit]:
        mileage = f"{c['mileage']:,.0f} {c['unit']}" if c["mileage"] is not None else "-"
        year = f"{c['year']:.0f}" if c["year"] else "-"
        print(f"{c['discount']:>5.0f}  {c['price']:>9,.0f}  {year:>4}  {mileage:>10}  {c['comparables']:>3}  {clean_text(c['title'], 50)}  {c['url']}")


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["discount", "price", "currency", "median", "comparables", "year", "mileage", "unit", "fuel", "transmission", "group", "location", "title", "url"]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            # website text that begins with = + - @ would be run as a formula by a spreadsheet
            writer.writerow({k: ("'" + str(v) if isinstance(v, str) and v[:1] in "=+-@" else v) for k, v in row.items()})


def make_menu(cw: CleanedWeb, source: str) -> tuple[dict, dict]:
    """The API's `make` input from its contract.json: {label: value} and the raw property."""
    prop = cw.contract(SOURCES[source][0]["slug"])["endpoints"][0]["input_schema"]["properties"]["make"]
    menu = {label: value for label, value in input_values(prop).items() if label.lower() != "default"}
    return menu, prop


def server_input(args: argparse.Namespace, cw: CleanedWeb) -> dict:
    """Translate the flags into the API's own inputs, using menu values read from its contract.json."""
    data: dict[str, Any] = {}
    if args.source == "willhaben":
        if args.min_year:
            data["min_year_model"] = args.min_year
        if args.min_price:
            data["min_price"] = int(args.min_price)
        if args.max_price:
            data["max_price"] = int(args.max_price)
        if args.max_mileage:
            data["max_mileage"] = int(args.max_mileage)
    else:
        data["is_new"] = "false"  # used cars only; the site lists new ones too
    if args.make:
        menu, _ = make_menu(cw, args.source)
        match = next((v for k, v in menu.items() if k.lower() == args.make.lower()), None)
        if match is None:
            sys.exit(f"'{args.make}' is not in the {args.source} make menu. Try --list-makes --source {args.source}.")
        data["make"] = match
    return data


def list_makes(source: str) -> None:
    menu, prop = make_menu(CleanedWeb(), source)
    print(f"{len(menu)} makes in the {source} make menu; the first 40 (value - label):")
    for label, value in list(menu.items())[:40]:
        print(f"  {value:>12} - {label}")
    status = prop.get("x-value-status")
    if isinstance(status, list):
        print(f"Values the contract marks 'verified': {status.count('verified')}; the rest are 'observed' and the site may refuse them.")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--source", choices=list(SOURCES), default="willhaben")
    p.add_argument("--make", help="a make from the API's make menu, e.g. VW or Toyota (see --list-makes)")
    p.add_argument("--min-year", type=int)
    p.add_argument("--max-price", type=float)
    p.add_argument("--min-price", type=float, help="drop listings below this price (sites sometimes show 1 for 'ask the seller')")
    p.add_argument("--max-mileage", type=float, help="in km")
    p.add_argument("--fuel", help="substring of the listing's fuel, e.g. Diesel, Benzin, Hybrid (applied to the records you read)")
    p.add_argument("--transmission", help="substring, e.g. Automatik, Schaltgetriebe, Automatic")
    p.add_argument("--keyword", action="append", help="must appear in the title or make and model (repeatable)")
    p.add_argument("--min-discount", type=float, default=10.0, help="percent below the comparables' median (default 10)")
    p.add_argument("--max-items", type=int, default=100, help="records to read; every record delivered is charged")
    p.add_argument("--out", default="out")
    p.add_argument("--list-makes", action="store_true", help="print the source's make menu from contract.json (no key)")
    p.add_argument("--sample", action="store_true", help="use synthetic sample records instead of running an API")
    args = p.parse_args(argv)

    if args.list_makes:
        list_makes(args.source)
        return 0

    normalize = SOURCES[args.source][1]
    if args.sample:
        records = json.loads((Path(__file__).parent / "sample" / f"{args.source}.json").read_text(encoding="utf-8"))
        print(f"Using {len(records)} synthetic sample records (no API run).")
    else:
        cw = CleanedWeb()
        try:
            result = cw.run(
                SOURCES[args.source][0]["api_id"], input=server_input(args, cw), max_items=args.max_items,
                state_dir=args.out, label=f"cars-{args.source}",
            )
        except CleanedWebError as error:
            print(f"error ({error.kind}): {error}", file=sys.stderr)
            return 1
        records = result.records
        print(f"Run {result.run_id}: {len(records)} records ({result.stop_reason}), {result.units_charged} Units charged.")

    cars = [c for c in (normalize(r) for r in records) if passes(c, args)]
    print(f"{len(cars)} of {len(records)} listings pass the filters.")
    deals = rank(cars, args.min_discount)
    if not deals:
        print(f"No listing is {args.min_discount:.0f}% or more below the median of at least 3 comparable cars. "
              "Read more records (--max-items) or lower --min-discount.")
    else:
        print_table(deals)
    write_csv(Path(args.out) / "deals.csv", deals)
    print(f"Wrote {len(deals)} deals to {Path(args.out) / 'deals.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
