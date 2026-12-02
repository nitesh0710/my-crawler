"""Cut the enriched master file into sellable packs and free samples.

Usage: .venv\\Scripts\\python.exe make_packs.py output\\<master>.csv
Writes to packs\\: All_India, one file per region, and a 20-row free sample per region
(the sample holds the most complete records, so it shows the product at its best).
"""
import csv, os, sys
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

REGION = {
    "North": ["Delhi", "Noida", "Faridabad", "Ludhiana", "Jaipur", "Gurugram", "Ghaziabad", "Kanpur", "Lucknow"],
    "West": ["Mumbai", "Ahmedabad", "Rajkot", "Pune", "Surat", "Vadodara"],
    "South": ["Chennai", "Coimbatore", "Bengaluru", "Hyderabad"],
    "East": ["Kolkata", "Howrah"],
    "Central": ["Indore", "Nagpur"],
}
COLS = ["Company", "Trade", "City", "Phone", "Extra_Phones", "Email", "Email_Valid", "Website",
        "Products", "Employees", "GSTIN", "LinkedIn", "Facebook", "Instagram", "Contact_Page", "Rating"]

def score(r):
    return sum(bool(r.get(k)) for k in ("Email", "Website", "Products", "GSTIN", "Extra_Phones", "Employees", "LinkedIn")) \
        + (2 if r.get("Email_Valid") == "yes" else 0)

def region_of(city):
    for reg, cities in REGION.items():
        if city in cities:
            return reg
    return "Other"

def save(rows, path, title):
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

def main(master):
    with open(master, encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if r.get("Phone") or r.get("Email")]
    rows.sort(key=score, reverse=True)
    os.makedirs("packs", exist_ok=True)
    save(rows, "packs/All_India_Fan_Motor_Manufacturers.xlsx", "All-India fan, motor, cooler & pump manufacturers")
    print(f"All_India: {len(rows)}")
    for f in os.listdir("packs"):
        if "Other" in f:
            os.remove(os.path.join("packs", f))
    for reg in REGION:   # rows with unknown city stay in the All-India pack only
        sub = [r for r in rows if region_of(r.get("City", "")) == reg]
        if not sub:
            continue
        save(sub, f"packs/{reg}_India_Fan_Motor_Manufacturers.xlsx", f"{reg} India fan & motor manufacturers")
        save(sub[:20], f"packs/FREE_SAMPLE_{reg}_20.xlsx", f"Free sample: 20 {reg} India manufacturers")
        print(f"{reg}: {len(sub)} (emails {sum(1 for r in sub if r.get('Email'))})")

if __name__ == "__main__":
    main(sys.argv[1])
