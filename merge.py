"""Merge one or more company CSVs into one de-duplicated file (by phone, then by website domain).

Usage: python merge.py <output.csv> <input1.csv> [input2.csv ...]

Accepts the converter's output (Company, Phone, Category, Website, City, Query) or your own CSV
(Company, Website, and optionally Phone, City, Trade). Header names are matched case-insensitively.
The output is rewritten on every run, never appended to.
"""
import csv, os, re, sys
from urllib.parse import urlparse

from deps import fail
from markets import country, phone as normalize_phone

ALIASES = {"country": "Country","company": "Company", "name": "Company", "company name": "Company", "title": "Company",
           "website": "Website", "url": "Website", "web site": "Website", "site": "Website",
           "phone": "Phone", "mobile": "Phone", "city": "City", "trade": "Query", "query": "Query",
           "segment": "Query", "category": "Category", "rating": "Category"}
FIELDS = ["Company", "Phone", "Category", "Website", "City", "Country", "Query"]


def domain(web):
    if not web:
        return ""
    host = urlparse(web if "://" in web else "http://" + web).hostname or ""
    return re.sub(r"^www\d?\.", "", host.lower())


def main(out, files):
    if not files:
        fail("usage: python merge.py <output.csv> <input1.csv> [input2.csv ...]")
    for f in files:
        if not os.path.isfile(f):
            fail(f"input file not found: {f}")
        if os.path.abspath(f) == os.path.abspath(out):
            fail("output would overwrite an input file; choose another output name")
    seen_p, seen_d, rows, dupes = set(), set(), [], 0
    for f in files:
        with open(f, encoding="utf-8-sig", newline="") as fh:
            rd = csv.DictReader(fh)
            heads = {ALIASES.get((h or "").strip().lower()) for h in rd.fieldnames or []}
            if "Company" not in heads:
                fail(f"{f} needs a Company column (found: {', '.join(rd.fieldnames or []) or 'none'})")
            for raw in rd:
                r = {}
                for k, v in raw.items():
                    key = ALIASES.get((k or "").strip().lower())
                    if key and not r.get(key):
                        r[key] = (v or "").strip()
                if not r.get("Company"):
                    continue
                region = country(r.get("Country")).alpha_2
                phone = normalize_phone(r.get("Phone"), region)
                web = r.get("Website", "")
                dom = domain(web)
                if (phone and phone in seen_p) or (dom and "indiamart" not in dom and dom in seen_d):
                    dupes += 1
                    continue
                if phone:
                    seen_p.add(phone)
                if dom:
                    seen_d.add(dom)
                cat = r.get("Category", "")
                rating = f"{float(cat):.1f}" if re.fullmatch(r"\d(\.\d+)?", cat) else ""
                rows.append({"Company": r["Company"], "Phone": phone, "Website": web, "City": r.get("City", ""),
                             "Country": region, "Query": r.get("Query", ""), "Category": rating})
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS); w.writeheader(); w.writerows(rows)
    print(f"merged {len(rows)} unique leads ({dupes} duplicates skipped) -> {out}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "", sys.argv[2:])
