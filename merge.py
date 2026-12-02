"""Merge Maps lead CSVs into one de-duplicated input (by phone, then by website domain)."""
import csv, re, sys
from urllib.parse import urlparse

out, files = sys.argv[1], sys.argv[2:]
seen_p, seen_d, rows = set(), set(), []
for f in files:
    with open(f, encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            phone = re.sub(r"\D", "", r.get("Phone", ""))[-10:]
            web = (r.get("Website") or "").strip()
            dom = urlparse(web).netloc.lower().replace("www.", "") if web else ""
            if (phone and phone in seen_p) or (dom and "indiamart" not in dom and dom in seen_d):
                continue
            seen_p.add(phone); seen_d.add(dom)
            rating = r.get("Category", "") if re.fullmatch(r"\d(\.\d)?", r.get("Category", "") or "") else ""
            rows.append({"Company": r["Company"].strip(), "Phone": phone, "Website": web, "City": r.get("City", ""),
                         "Query": r.get("Query") or r.get("Segment", ""), "Category": rating})
with open(out, "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=["Company", "Phone", "Category", "Website", "City", "Query"])
    w.writeheader(); w.writerows(rows)
print("merged", len(rows), "unique leads")
