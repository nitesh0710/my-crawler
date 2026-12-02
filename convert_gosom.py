"""Convert google-maps-scraper (github.com/gosom/google-maps-scraper) CSV output.

  python convert_gosom.py leads   <maps_results.csv> <out.csv> [--queries queries.txt]
  python convert_gosom.py buyers  <maps_results.csv> <out.csv> [--queries queries.txt]

'leads' output is the input of merge.py (Company, Phone, Category, Website, City, Query); rows without
a phone are skipped. 'buyers' keeps every row with extra columns for outreach targeting.
City comes from the complete_address JSON column, then the address text, then the query ("... in City, ...").
Exit code 4 means the scraper produced no usable rows (no results, blocked, or wrong file).
"""
import argparse, csv, json, os, re, sys

from deps import fail

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
REQUIRED = {"title", "phone", "website", "address"}
KNOWN = ["Delhi", "Mumbai", "Ahmedabad", "Rajkot", "Coimbatore", "Pune", "Chennai", "Bengaluru", "Bangalore",
         "Kolkata", "Ludhiana", "Hyderabad", "Jaipur", "Faridabad", "Noida", "Surat", "Indore", "Nagpur",
         "Vadodara", "Kanpur", "Lucknow", "Ghaziabad", "Howrah", "Gurugram", "Gurgaon"]
RENAME = {"Bangalore": "Bengaluru", "Gurgaon": "Gurugram"}
LEAD_FIELDS = ["Company", "Phone", "Category", "Website", "City", "Query"]
BUYER_FIELDS = ["Company", "Buyer_Type", "Maps_Category", "City", "Phone", "Email", "Website", "Rating",
                "Reviews", "Address"]


def phone10(p):
    d = re.sub(r"\D", "", p or "")
    if d.startswith("91") and len(d) == 12:
        d = d[2:]
    d = d.lstrip("0")
    return d if len(d) == 10 else ""


def city_of(row, query):
    try:
        c = (json.loads(row.get("complete_address") or "{}") or {}).get("city") or ""
        if c:
            return RENAME.get(c, c)
    except (ValueError, AttributeError):
        pass
    addr = (row.get("address") or "").lower()
    for c in KNOWN:
        if c.lower() in addr:
            return RENAME.get(c, c)
    m = re.search(r" in ([A-Za-z ]+)(,|$)", query or "")
    return m.group(1).strip() if m else ""


def rating(v):
    try:
        return f"{float(v):.1f}" if v not in (None, "") and float(v) > 0 else ""
    except ValueError:
        return ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["leads", "mfr", "buyers"]); ap.add_argument("src"); ap.add_argument("out")
    ap.add_argument("--queries", help="the query file given to the scraper (maps numeric input_id to its query)")
    a = ap.parse_args()
    mode = "leads" if a.mode == "mfr" else a.mode
    if not os.path.isfile(a.src):
        fail(f"Maps results file not found: {a.src}")
    queries = []
    if a.queries:
        if not os.path.isfile(a.queries):
            fail(f"query file not found: {a.queries}")
        with open(a.queries, encoding="utf-8-sig") as f:
            queries = [q.split("#!#")[0].strip() for q in f if q.strip()]
    rows, seen = [], set()
    with open(a.src, encoding="utf-8-sig", errors="replace", newline="") as f:
        rd = csv.DictReader(f)
        if not rd.fieldnames:            # the scraper writes an empty file when it found nothing
            print("ERROR: no usable listings: the scraper returned an empty file. The search returned nothing, "
                  "or Google blocked the scraper (CAPTCHA/consent page). Stop and retry later with fewer queries.",
                  file=sys.stderr)
            sys.exit(4)
        missing = REQUIRED - set(rd.fieldnames or [])
        if missing:
            fail(f"{a.src} does not look like google-maps-scraper CSV output (missing: {', '.join(sorted(missing))})")
        for r in rd:
            title = (r.get("title") or "").strip()
            ph = phone10(r.get("phone"))
            key = ph or title.lower()
            if not title or key in seen:
                continue
            seen.add(key)
            q = (r.get("input_id") or "").strip()
            q = queries[int(q)] if q.isdigit() and int(q) < len(queries) else (q if " in " in q else "")
            trade = re.sub(r" in .*$", "", q) or (r.get("category") or "").strip()
            city = city_of(r, q)
            emails = ", ".join(dict.fromkeys(e.lower() for e in EMAIL_RE.findall(r.get("emails") or "")))
            if mode == "buyers":
                rows.append({"Company": title, "Buyer_Type": trade, "Maps_Category": r.get("category", ""),
                             "City": city, "Phone": ph, "Email": emails, "Website": r.get("website", ""),
                             "Rating": rating(r.get("review_rating")), "Reviews": r.get("review_count", "") or "0",
                             "Address": r.get("address", "")})
            elif ph:
                rows.append({"Company": title, "Phone": ph, "Category": rating(r.get("review_rating")),
                             "Website": r.get("website", ""), "City": city, "Query": trade})
    if mode == "buyers":   # best targets first: has phone, has email, more reviews
        rows.sort(key=lambda x: (bool(x["Phone"]), bool(x["Email"]), float(x["Reviews"] or 0)), reverse=True)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=BUYER_FIELDS if mode == "buyers" else LEAD_FIELDS)
        w.writeheader(); w.writerows(rows)
    print(mode, len(rows), "rows ->", a.out,
          "| with phone", sum(1 for x in rows if x["Phone"]), "| with email", sum(1 for x in rows if x.get("Email")))
    if not rows:
        print("ERROR: no usable listings. The search returned nothing, or Google blocked the scraper "
              "(CAPTCHA/consent page). Stop and retry later with fewer queries.", file=sys.stderr)
        sys.exit(4)


if __name__ == "__main__":
    main()
