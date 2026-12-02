import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from markets import country, phone, pycountry, scope_query


class MarketTests(unittest.TestCase):
    def test_default_and_supported_countries(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(country().alpha_2, "US")
        for entry in pycountry.countries:
            self.assertEqual(country(entry.alpha_2).alpha_2, entry.alpha_2)
            self.assertEqual(scope_query("pumps in {country}", entry), "pumps in " + entry.name)
        self.assertEqual(scope_query("pumps in Cleveland", country("US")), "pumps in Cleveland, United States")
        self.assertEqual(scope_query("pumps in Manchester, GB", country("GB")), "pumps in Manchester, GB")
        self.assertEqual(phone("020 7946 0958", "GB"), "+442079460958")
        self.assertEqual(phone("(202) 555-0142", "US"), "+12025550142")

    def test_maps_country_filter_and_exports(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            raw, converted, merged = [root / n for n in ("raw.csv", "converted.csv", "merged.csv")]
            with raw.open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=["title", "phone", "website", "address", "complete_address"])
                writer.writeheader()
                for name, region, number in [("London", "GB", "020 7946 0958"), ("Boston", "US", "202-555-0142")]:
                    writer.writerow(dict(title=name, phone=number, website="", address="",
                                         complete_address=json.dumps({"country": region, "city": name})))
            env = dict(os.environ, CRAWLER_COUNTRY="GB")
            def run(*args):
                subprocess.run([sys.executable, *args], env=env, check=True, capture_output=True)
            run("convert_gosom.py", "leads", raw, converted)
            run("merge.py", merged, converted)
            with merged.open(encoding="utf-8-sig") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([(r["Country"], r["Phone"]) for r in rows], [("GB", "+442079460958")])
            run("make_packs.py", merged, "--out", root)
            self.assertTrue((root / "Leads_GB.xlsx").is_file())
            run("make_messages.py", merged, "--out", root)
            with (root / "messages_1-1.csv").open(encoding="utf-8-sig") as stream:
                self.assertTrue(next(csv.DictReader(stream))["WhatsApp_Link"].startswith("https://wa.me/442079460958?"))
