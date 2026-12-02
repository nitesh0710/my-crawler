"""Convert google-maps-scraper (gosom) CSV output.

  python convert_gosom.py buyers  data\\buyers_raw.csv  data\\queries.txt  sales\\buyer_targets.csv
  python convert_gosom.py mfr     data\\mfr_raw.csv     data\\queries.txt  data\\mfr_new.csv

'mfr' output matches merge.py input (Company, Phone, Category, Website, City, Query).
Rows are matched to their query by input_id when present, else by line order is unknown,
so City is parsed from the address as a fallback.
"""
import csv, re, sys
csv.field_size_limit(10**8)

KNOWN = ["Delhi", "Mumbai", "Ahmedabad", "Rajkot", "Coimbatore", "Pune", "Chennai", "Bengaluru", "Bangalore",
         "Kolkata", "Ludhiana", "Hyderabad", "Jaipur", "Faridabad", "Noida", "Surat", "Indore", "Nagpur",
         "Vadodara", "Kanpur", "Lucknow", "Ghaziabad", "Howrah", "Gurugram", "Gurgaon"]

def phone10(p):
    d = re.sub(r"\D", "", p or "")
    if d.startswith("91") and len(d) == 12:
        d = d[2:]
    d = d.lstrip("0")
    return d if len(d) == 10 else ""

def city_of(addr, query):
    for c in KNOWN:
        if c.lower() in (addr or "").lower():
            return {"Bangalore": "Bengaluru", "Gurgaon": "Gurugram"}.get(c, c)
    m = re.search(r" in ([A-Za-z ]+),", query or "")
    return m.group(1).strip() if m else ""

def main(mode, src, qfile, out):
    queries = [q.strip() for q in open(qfile, encoding="utf-8-sig") if q.strip()]
    rows, seen = [], set()
    with open(src, encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f):
            title = (r.get("title") or "").strip()
            ph = phone10(r.get("phone"))
            key = ph or title.lower()
            if not title or key in seen:
                continue
            seen.add(key)
            q = r.get("input_id") or ""
            if q.isdigit() and int(q) < len(queries):
                q = queries[int(q)]
            elif " in " not in q:        # UUID input_id: fall back to the Maps category
                q = ""
            trade = re.sub(r" in .*$", "", q) or (r.get("category") or "").strip()
            city = city_of(r.get("address"), q)
            emails = ", ".join(e for e in re.split(r"[,;\s]+", r.get("emails") or "") if "@" in e)
            if mode == "buyers":
                rows.append({"Company": title, "Buyer_Type": trade, "Maps_Category": r.get("category", ""),
                             "City": city, "Phone": ph, "Email": emails, "Website": r.get("website", ""),
                             "Rating": r.get("review_rating", ""), "Reviews": r.get("review_count", ""),
                             "Address": r.get("address", "")})
            else:
                if not ph:
                    continue
                rows.append({"Company": title, "Phone": ph, "Category": r.get("review_rating", ""),
                             "Website": r.get("website", ""), "City": city, "Query": trade})
    if mode == "buyers":   # best targets first: has phone, has email, more reviews
        rows.sort(key=lambda x: (bool(x["Phone"]), bool(x["Email"]), float(x["Reviews"] or 0)), reverse=True)
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    print(mode, len(rows), "rows ->", out,
          "| with phone", sum(1 for x in rows if x["Phone"]), "| with email", sum(1 for x in rows if x.get("Email")))

if __name__ == "__main__":
    main(*sys.argv[1:5])
