"""Post-clean an enriched file (the .csv and its matching .xlsx) in place.

Usage: python clean.py <enriched.csv> [--no-mx]

Email rules:
- strip junk prefixes (u003e, leading _ or .)
- drop placeholder addresses and bare provider addresses (info@gmail.com)
- keep only emails on the company's own website domain or a public mail provider
  (drops platform staff like @tradeindia.com and web-designer credits)
- an email that shows up for several companies is kept only where its domain matches the website
Running it twice gives the same result.
"""
import argparse, csv, os, re
from collections import Counter
from urllib.parse import urlparse

from deps import fail, require

FREE = {"gmail.com", "yahoo.com", "yahoo.in", "yahoo.co.in", "hotmail.com", "outlook.com", "rediffmail.com",
        "live.com", "icloud.com", "ymail.com", "rediff.com"}
GENERIC_LOCAL = {"info", "contact", "sales", "admin", "support", "mail", "enquiry"}


def base(host):
    host = host.lower().split(":")[0]
    host = re.sub(r"^www\d?\.", "", host)
    parts = host.split(".")
    return ".".join(parts[-3:]) if len(parts) > 2 and parts[-2] in ("co", "org", "net", "ac") else ".".join(parts[-2:])


def tidy(m):
    return re.sub(r"^(u003e|u003c|%20|_|\.|-)+", "", m.strip().lower())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path"); ap.add_argument("--no-mx", action="store_true")
    a = ap.parse_args()
    require("openpyxl", "dns")
    from enrich import BAD_EMAIL, mx_ok, write_outputs
    if not os.path.isfile(a.path):
        fail(f"file not found: {a.path}")
    with open(a.path, encoding="utf-8-sig", newline="") as f:
        rd = csv.DictReader(f); fields = rd.fieldnames or []; rows = list(rd)
    if "Email" not in fields or "Website" not in fields:
        fail(f"{a.path} is not an enriched file (needs Email and Website columns)")
    owner_count = Counter()
    for r in rows:
        for m in {tidy(x) for x in (r.get("Email") or "").split(",") if x.strip()}:
            owner_count[m] += 1
    changed = 0
    for r in rows:
        w = (r.get("Website") or "").strip()
        site = base(urlparse(w if "://" in w else "http://" + w).netloc) if w else ""
        out = []
        for m in [tidy(x) for x in (r.get("Email") or "").split(",") if x.strip()]:
            if "@" not in m or BAD_EMAIL.search(m) or m in out:
                continue
            local, dom = m.split("@", 1)
            if dom in FREE and local in GENERIC_LOCAL:
                continue                      # info@gmail.com etc.
            own = site and base(dom) == site
            if not own and dom not in FREE:
                continue                      # platform / designer / other company
            if owner_count[m] > 1 and not own:
                continue
            out.append(m)
        new = ", ".join(out)
        if new != (r.get("Email") or ""):
            changed += 1
            r["Email"] = new
            r["Email_Valid"] = (("yes" if mx_ok(out[0].split("@")[1]) else "no") if not a.no_mx else "unchecked") if out else ""
    stem = a.path[:-4] if a.path.lower().endswith(".csv") else a.path
    with open(a.path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)
    if os.path.exists(stem + ".xlsx"):
        write_outputs(rows, stem, fields)     # keep the Excel copy in sync with the cleaned CSV
    print("cleaned rows:", changed, "| rows with email:", sum(1 for r in rows if r.get("Email")))


if __name__ == "__main__":
    main()
