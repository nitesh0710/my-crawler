"""Post-clean an enriched CSV in place.

Email rules:
- strip junk prefixes (u003e, leading _ or .)
- drop placeholder addresses and bare provider addresses (info@gmail.com)
- keep only emails on the company's own website domain or a public mail provider
  (drops platform staff like @tradeindia.com and web-designer credits)
- an email that shows up for several companies is kept only where its domain matches the website
"""
import csv, re, sys
from collections import Counter
from urllib.parse import urlparse
from enrich import BAD_EMAIL, mx_ok

FREE = {"gmail.com", "yahoo.com", "yahoo.in", "yahoo.co.in", "hotmail.com", "outlook.com", "rediffmail.com",
        "live.com", "icloud.com", "ymail.com", "rediff.com"}
GENERIC_LOCAL = {"info", "contact", "sales", "admin", "support", "mail", "enquiry"}

def base(host):
    host = host.lower().split(":")[0]
    host = re.sub(r"^www\d?\.", "", host)
    parts = host.split(".")
    return ".".join(parts[-3:]) if len(parts) > 2 and parts[-2] in ("co", "org", "net", "ac") else ".".join(parts[-2:])

def tidy(m):
    m = re.sub(r"^(u003e|u003c|%20|_|\.|-)+", "", m.strip().lower())
    return m

def main(path):
    with open(path, encoding="utf-8-sig") as f:
        rd = csv.DictReader(f); fields = rd.fieldnames; rows = list(rd)
    owner_count = Counter()
    for r in rows:
        for m in {tidy(x) for x in (r.get("Email") or "").split(",") if x.strip()}:
            owner_count[m] += 1
    changed = 0
    for r in rows:
        site = base(urlparse(r.get("Website") or "").netloc) if r.get("Website") else ""
        out = []
        for m in [tidy(x) for x in (r.get("Email") or "").split(",") if x.strip()]:
            if "@" not in m or BAD_EMAIL.search(m) or m in out:
                continue
            local, dom = m.split("@", 1)
            dbase = base(dom)
            if dom in FREE and local in GENERIC_LOCAL:
                continue                      # info@gmail.com etc.
            own = site and dbase == site
            if not own and dom not in FREE:
                continue                      # platform / designer / other company
            if owner_count[m] > 1 and not own:
                continue
            out.append(m)
        new = ", ".join(out)
        if new != (r.get("Email") or ""):
            changed += 1
            r["Email"] = new
            r["Email_Valid"] = ("yes" if mx_ok(out[0].split("@")[1]) else "no") if out else ""
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)
    print("cleaned rows:", changed, "| rows with email:", sum(1 for r in rows if r.get("Email")))

if __name__ == "__main__":
    main(sys.argv[1])
