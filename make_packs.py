"""Cut an enriched (and cleaned) file into Excel packs and free samples.

Usage: python make_packs.py <enriched.csv> [--out packs] [--name Leads] [--sample 20]

Writes <out>/<name>_All.xlsx, one <name>_<Region>.xlsx per region with rows, and
<name>_Sample_<Region>.xlsx (the most complete rows first). Packs use country codes, with regional groups for known Indian cities.
Re-running replaces this name's earlier pack files in <out>; other files are left alone.
"""
import argparse, csv, glob, os

from deps import fail, require
from markets import country

REGION = {
    "North": ["Delhi", "New Delhi", "Noida", "Faridabad", "Ludhiana", "Jaipur", "Gurugram", "Ghaziabad", "Kanpur", "Lucknow"],
    "West": ["Mumbai", "Ahmedabad", "Rajkot", "Pune", "Surat", "Vadodara"],
    "South": ["Chennai", "Coimbatore", "Bengaluru", "Hyderabad"],
    "East": ["Kolkata", "Howrah"],
    "Central": ["Indore", "Nagpur"],
}
COLS = ["Company", "Country", "Trade", "City", "Phone", "Extra_Phones", "Email", "Email_Valid", "Website",
        "Products", "Employees", "GSTIN", "LinkedIn", "Facebook", "Instagram", "Contact_Page", "Rating"]


def score(r):
    return sum(bool(r.get(k)) for k in ("Email", "Website", "Products", "GSTIN", "Extra_Phones", "Employees", "LinkedIn")) \
        + (2 if r.get("Email_Valid") == "yes" else 0)


def region_of(city, market=None):
    code = country(market).alpha_2
    if code != "IN":
        return code
    for reg, cities in REGION.items():
        if city in cities:
            return reg
    return code


def save(rows, path, title):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook(); ws = wb.active; ws.title = "Leads"
    ws.append(COLS)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="0C7A63")
    for r in rows:
        ws.append([r.get(k, "") for k in COLS])
    ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = min(42, max(10, max(len(str(c.value or "")) for c in col[:60]) + 2))
    a = wb.create_sheet("About")
    for line in [(title, ""), ("Records", len(rows)),
                 ("With email", sum(1 for r in rows if r.get("Email"))),
                 ("Sources", "Public business listings + each company's own website"),
                 ("Use", "B2B contact only. Remove any company that asks to opt out.")]:
        a.append(list(line))
    a.column_dimensions["A"].width = 22; a.column_dimensions["B"].width = 70
    wb.save(path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("master"); ap.add_argument("--out", default="packs"); ap.add_argument("--name", default="Leads")
    ap.add_argument("--sample", type=int, default=20)
    a = ap.parse_args()
    require("openpyxl")
    if not os.path.isfile(a.master):
        fail(f"file not found: {a.master}")
    with open(a.master, encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r.get("Phone") or r.get("Email")]
    rows.sort(key=score, reverse=True)
    os.makedirs(a.out, exist_ok=True)
    for old in glob.glob(os.path.join(glob.escape(a.out), glob.escape(a.name) + "_*.xlsx")):
        os.remove(old)                         # only this name's previous packs
    save(rows, os.path.join(a.out, f"{a.name}_All.xlsx"), f"{a.name}: all records")
    print(f"All: {len(rows)}")
    groups = {}
    for row in rows:
        groups.setdefault(region_of(row.get("City", ""), row.get("Country")), []).append(row)
    for reg, sub in groups.items():
        if not sub:
            continue
        save(sub, os.path.join(a.out, f"{a.name}_{reg}.xlsx"), f"{a.name}: {reg}")
        save(sub[: a.sample], os.path.join(a.out, f"{a.name}_Sample_{reg}.xlsx"), f"{a.name}: free sample, {reg}")
        print(f"{reg}: {len(sub)} (emails {sum(1 for r in sub if r.get('Email'))})")


if __name__ == "__main__":
    main()
