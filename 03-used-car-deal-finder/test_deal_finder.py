import argparse
import json
import unittest
from pathlib import Path

from deal_finder import normalize_blocket, normalize_craigslist, passes, rank, score_deals

HERE = Path(__file__).parent


def flags(**kw):
    base = dict(min_year=None, max_price=None, max_mileage=None, min_price=None, fuel=None, transmission=None, keyword=None)
    return argparse.Namespace(**{**base, **kw})


def cars(source, normalize):
    return [normalize(r) for r in json.loads((HERE / "sample" / f"{source}.json").read_text())]


class DealFinderTests(unittest.TestCase):
    def test_blocket_mil_is_converted_to_km(self):
        def rec(mileage, unit):
            return {"price": {"amount": 1}, "vehicle": {"make": "Volvo", "model": "V60", "year": 2018, "mileage": mileage, "mileage_unit": unit}}

        self.assertEqual(normalize_blocket(rec(8500, "SCANDINAVIAN_MILE"))["mileage"], 85000)
        self.assertEqual(normalize_blocket(rec(8500, "mil"))["mileage"], 85000)
        self.assertEqual(normalize_blocket(rec(8500, "km"))["mileage"], 8500)
        self.assertEqual(normalize_blocket(rec(8500, "miles"))["mileage"], 8500)
        self.assertEqual(normalize_blocket(rec(8500, "SCANDINAVIAN_MILE"))["group"], "volvo v60")

    def test_craigslist_group_and_odometer(self):
        car = cars("craigslist", normalize_craigslist)[0]
        self.assertEqual(car["group"], "toyota tacoma")
        self.assertEqual(car["mileage"], 120000)
        self.assertEqual(car["year"], 2012)

    def test_craigslist_nested_record_with_gaps(self):
        car = normalize_craigslist({"title": "2006 TOYOTA RAV-4. 4DR SUV", "url": "u", "price": {"amount": 4500.0, "typed": 4500}, "vehicle": {"make_model_trim": "2006  Toyota RAV4 Sport", "odometer": "189"}})
        self.assertEqual((car["group"], car["year"], car["mileage"], car["price"], car["currency"]), ("toyota rav4", 2006, 189, 4500, "USD"))
        bare = normalize_craigslist({"title": "2010 Honda Civic", "url": "u"})  # no vehicle block, no price
        self.assertEqual((bare["group"], bare["year"], bare["price"]), ("honda civic", 2010, None))
        self.assertFalse(passes(bare, flags()))

    def test_filters_drop_cars_without_the_filtered_value(self):
        c = cars("blocket", normalize_blocket)
        self.assertFalse(any(passes(x, flags()) and x["price"] is None for x in c))  # no price -> never passes
        self.assertEqual(len([x for x in c if passes(x, flags())]), 6)
        self.assertEqual(len([x for x in c if passes(x, flags(min_year=2018))]), 4)
        self.assertEqual(len([x for x in c if passes(x, flags(fuel="diesel", transmission="automatisk"))]), 3)
        self.assertEqual(len([x for x in c if passes(x, flags(max_mileage=80000))]), 2)
        self.assertEqual(len([x for x in c if passes(x, flags(keyword=["volvo", "v60"]))]), 5)

    def test_ranks_the_cheap_car_first_and_needs_three_comparables(self):
        c = [x for x in cars("blocket", normalize_blocket) if passes(x, flags())]
        deals = rank(c, 10)
        self.assertEqual(deals[0]["url"], "https://cars.example/blocket/4")
        self.assertGreater(deals[0]["discount"], 20)
        saab = [x for x in score_deals(c) if x["group"].startswith("saab")][0]
        self.assertIsNone(saab["discount"])  # one Saab: no comparables, so no verdict

    def test_craigslist_deal(self):
        c = [x for x in cars("craigslist", normalize_craigslist) if passes(x, flags())]
        self.assertEqual(rank(c, 10)[0]["url"], "https://cars.example/cl/4")


if __name__ == "__main__":
    unittest.main()
