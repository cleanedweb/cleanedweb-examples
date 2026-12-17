# 03 - Used-car deal finder

Read used-car listings, apply your filters, and rank the cars priced well below comparable listings.

| `--source` | Catalog API | Currency |
| --- | --- | --- |
| `willhaben` (default) | [Willhaben Used Cars](https://cleanedweb.com/catalog/willhaben-used-cars-api/?utm_source=github&utm_medium=cleanedweb-examples), Austria | EUR |
| `autotrader-nz` | [Auto Trader NZ Listing Search](https://cleanedweb.com/catalog/autotrader-co-nz-listing-search-api/?utm_source=github&utm_medium=cleanedweb-examples), New Zealand | NZD |

> This example uses plain HTTP (`httpx`) so it needs no SDK; `cw_http.py` is the small client it uses. The
> official [Python SDK](https://github.com/cleanedweb/cleanedweb-python) does the same with less code.

## Try it without a key

```bash
pip install -r requirements.txt
python deal_finder.py --list-makes                       # live read of the willhaben contract.json: no key, free
python deal_finder.py --list-makes --source autotrader-nz
python deal_finder.py --sample                           # synthetic willhaben records, no API run
python deal_finder.py --sample --source autotrader-nz
```

`--list-makes` shows how the example turns `--make VW` into the API's own input: each API's `make` input is a
menu whose labels and values are published in `contract.json`, so `VW` becomes `"make": "1065"` on willhaben and
`Toyota` becomes `"make": "toyota"` on Auto Trader NZ.

## Run it for real

```bash
export CLEANEDWEB_API_KEY=...
python deal_finder.py --make VW --min-year 2016 --min-price 3000 --max-price 20000 --max-mileage 150000 --fuel diesel --max-items 100
python deal_finder.py --source autotrader-nz --make Toyota --min-year 2012 --max-price 15000 --max-items 100
```

Cost: charged per record delivered (5,000 free once, then prepaid from $1 per 1,000); `--max-items` caps it
(default 100). Both APIs open each listing's own page for the full vehicle details, so a run takes minutes, not
seconds; `cw_http` waits for it and keeps the run id in `--out` so an interrupted run is picked up again.

Filters:

- Sent to the API (so you pay only for matching records): willhaben `--make`, `--min-year` (`min_year_model`),
  `--min-price`, `--max-price` and `--max-mileage`; Auto Trader NZ `--make` and used cars only (`is_new: false`).
- Applied to the records you read: every price, year and mileage filter again, `--fuel`, `--transmission` and all
  `--keyword`s. A listing with no value for a filtered field is dropped, never assumed to match.

## What "deal" means

A car is a deal when its price is at least `--min-discount` percent (default 10) below the **median price of
comparable listings in the same run**: the same make and model, model year within 3 years, at least 3 comparables
including itself. Cars with fewer than 3 comparables get no verdict. This is a screening aid over one bounded
sample of one website, not a valuation: read the listing, check the history and inspect the car.

Output: a table on screen and `out/deals.csv` (gitignored).

## Things worth knowing

- **Record shape.** Both APIs return nested records. willhaben: `vehicle.make`, `vehicle.model`, `vehicle.year`,
  `vehicle.mileage` (km), `vehicle.fuel`, `vehicle.transmission`, `price.amount` with `price.currency`,
  `location.name` and `location.district`. Auto Trader NZ: the same `vehicle` names except
  `vehicle.odometer_reading` with `vehicle.odometer_unit` and `vehicle.fuel_type_1`, `price.amount` with no
  currency (the example assumes NZD), and `location.area` and `location.region`.
- **Mileage is km.** willhaben reports km; an Auto Trader NZ odometer in miles is converted. `--max-mileage` is km.
- **Site vocabulary.** Fuel and gearbox values are the site's own words: willhaben says `Benzin`, `Diesel`,
  `Automatik`, `Schaltgetriebe`; Auto Trader NZ says `Petrol`, `Hybrid`, `Automatic`. The filters match substrings.
- **Comparable groups.** Make and model; a record without them (for example one read with `enrich_records: false`)
  falls back to the first two words of its title.
- **Placeholder prices.** Some listings show a token price ("price on request"). Use `--min-price` so they are
  neither paid for nor ranked as bargains.
- **Menus can drift.** The willhaben contract marks one make `verified` and the rest `observed`; a value the site no
  longer offers is refused with a `422`, never silently ignored.
- **Coverage.** Read the `limitations` of any API before relying on it
  ([catalog APIs](https://cleanedweb.com/docs/catalog-apis/?utm_source=github&utm_medium=cleanedweb-examples)).
- Listing text is data from a website; cells starting with `=`, `+`, `-` or `@` are prefixed with `'` in the CSV.

## Files

`deal_finder.py`, `test_deal_finder.py` (`python test_deal_finder.py`), `cw_http.py` (copied from `../shared/`),
`sample/` (synthetic records in the APIs' nested shape, made-up values and URLs).
