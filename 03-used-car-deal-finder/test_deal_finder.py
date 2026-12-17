import argparse
import json
import unittest
from pathlib import Path
from unittest import mock

import deal_finder
from deal_finder import normalize_autotrader_nz, normalize_willhaben, passes, rank, score_deals

HERE = Path(__file__).parent


def flags(**kw):
    base = dict(min_year=None, max_price=None, max_mileage=None, min_price=None, fuel=None, transmission=None, keyword=None)
    return argparse.Namespace(**{**base, **kw})


def cars(source, normalize):
    return [normalize(r) for r in json.loads((HERE / "sample" / f"{source}.json").read_text(encoding="utf-8"))]


class FakeContract:
    """Stands in for CleanedWeb: contract.json with a make menu in each API's own shape."""

    MENUS = {
        "willhaben-used-cars-api": {"x-enum-labels": ["VW", "Audi"], "anyOf": [{"type": "string", "enum": ["1065", "1003"]}]},
        "autotrader-co-nz-listing-search-api": {"type": "string", "enum": ["default", "toyota"], "x-enum-labels": ["Default", "Toyota"]},
    }

    def contract(self, slug):
        return {"endpoints": [{"input_schema": {"properties": {"make": self.MENUS[slug]}}}]}


class DealFinderTests(unittest.TestCase):
    def test_willhaben_record(self):
        car = cars("willhaben", normalize_willhaben)[3]
        self.assertEqual((car["group"], car["year"], car["mileage"], car["price"], car["currency"]), ("vw golf", 2018, 88000, 12900, "EUR"))
        self.assertEqual(car["location"], "Vorchdorf, Gmunden")
        self.assertEqual(cars("willhaben", normalize_willhaben)[0]["location"], "Linz")  # town and district equal: once

    def test_group_falls_back_to_the_title(self):
        # list-level records (enrich_records false) carry no make or model
        car = normalize_willhaben({"title": "VW Golf 1,6 TDI", "url": "u", "price": {"amount": "9500.0"}, "vehicle": {"year": "2016"}})
        self.assertEqual((car["group"], car["price"], car["currency"]), ("vw golf", 9500, "EUR"))
        bare = normalize_willhaben({"title": "Skoda Fabia", "url": "u"})  # no price
        self.assertFalse(passes(bare, flags()))

    def test_autotrader_nz_odometer_and_currency(self):
        c = cars("autotrader-nz", normalize_autotrader_nz)
        self.assertEqual((c[0]["group"], c[0]["year"], c[0]["mileage"], c[0]["currency"]), ("toyota prius", 2012, 72162, "NZD"))
        self.assertEqual(c[0]["location"], "North Shore, Auckland")
        self.assertEqual(c[5]["mileage"], 72420)  # 45,000 miles in km

    def test_filters_drop_cars_without_the_filtered_value(self):
        c = cars("willhaben", normalize_willhaben)
        self.assertEqual(len([x for x in c if passes(x, flags())]), 7)  # the Passat has no price
        self.assertEqual(len([x for x in c if passes(x, flags(min_year=2018))]), 4)
        self.assertEqual(len([x for x in c if passes(x, flags(fuel="diesel", transmission="automatik"))]), 4)
        self.assertEqual(len([x for x in c if passes(x, flags(max_mileage=90000))]), 3)
        self.assertEqual(len([x for x in c if passes(x, flags(keyword=["vw", "golf"]))]), 6)

    def test_ranks_the_cheap_car_first_and_needs_three_comparables(self):
        c = [x for x in cars("willhaben", normalize_willhaben) if passes(x, flags())]
        deals = rank(c, 10)
        self.assertEqual(deals[0]["url"], "https://cars.example/willhaben/4")
        self.assertGreater(deals[0]["discount"], 20)
        scored = {x["url"].rsplit("/", 1)[1]: x for x in score_deals(c)}
        self.assertIsNone(scored["6"]["discount"])  # one Skoda: no comparables, so no verdict
        self.assertIsNone(scored["8"]["discount"])  # 2012 Golf: no other Golf within 3 model years

    def test_autotrader_nz_deal(self):
        c = [x for x in cars("autotrader-nz", normalize_autotrader_nz) if passes(x, flags())]
        self.assertEqual(rank(c, 10)[0]["url"], "https://cars.example/autotrader-nz/4")

    def test_server_input_uses_the_contract_menus(self):
        args = argparse.Namespace(source="willhaben", make="vw", min_year=2016, min_price=3000, max_price=20000, max_mileage=150000)
        self.assertEqual(deal_finder.server_input(args, FakeContract()),
                         {"make": "1065", "min_year_model": 2016, "min_price": 3000, "max_price": 20000, "max_mileage": 150000})
        args = argparse.Namespace(source="autotrader-nz", make="Toyota", min_year=2016, min_price=None, max_price=15000, max_mileage=None)
        self.assertEqual(deal_finder.server_input(args, FakeContract()), {"is_new": "false", "make": "toyota"})
        with mock.patch("sys.exit", side_effect=SystemExit) as exit_:
            with self.assertRaises(SystemExit):
                deal_finder.server_input(argparse.Namespace(**{**vars(args), "make": "Lada"}), FakeContract())
            self.assertIn("not in the autotrader-nz make menu", exit_.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
