"""Pick the best-fit buyers and write personalised WhatsApp first-contact messages with click-to-send links.

Usage: .venv\\Scripts\\python.exe make_messages.py <count> [--skip N]
Writes sales\\messages_batch_<n>.md and .csv. Skips anyone in sales\\do_not_contact.csv or already in sales\\tracker.csv.
"""
import csv, os, re, sys
from urllib.parse import quote

SENDER = os.environ.get("SENDER_NAME", "Your Name")
BRAND = os.environ.get("BRAND_NAME", "Your Agency")

REGION = {
    "North": ["Delhi", "Noida", "Faridabad", "Ludhiana", "Jaipur", "Gurugram", "Ghaziabad", "Kanpur", "Lucknow"],
    "West": ["Mumbai", "Ahmedabad", "Rajkot", "Pune", "Surat", "Vadodara"],
    "South": ["Chennai", "Coimbatore", "Bengaluru", "Hyderabad"],
    "East": ["Kolkata", "Howrah"],
    "Central": ["Indore", "Nagpur"],
}
# (pattern on category+name, what they supply, priority)
FITS = [
    (r"winding|copper|enamel|wire", "copper and winding wire", 1),
    (r"capacitor", "capacitors", 1),
    (r"lamination|stamping|crngo", "laminations and stampings", 1),
    (r"die.?cast|foundry|casting|aluminium", "castings", 1),
    (r"bearing", "bearings", 2),
    (r"blade|mould|mold|plastic", "fan blades and moulded parts", 2),
    (r"electronic parts|pcb|controller|semi ?conductor", "electronic components", 2),
    (r"corrugat|carton|packag|box", "packaging and cartons", 3),
]
EXCLUDE = re.compile(r"\bfans?\b|cooler|pump|store|shop|appliance|decorator|educational|home|auto parts|refrigerator|led video", re.I)

def region_of(city):
    for r, cs in REGION.items():
        if city in cs:
            return r
    return ""

def fit(row):
    text = f"{row['Buyer_Type']} {row['Company']}".lower()
    if EXCLUDE.search(row["Company"]) or EXCLUDE.search(row["Buyer_Type"]):
        return None
    for pat, supply, pr in FITS:
        if re.search(pat, text):
            return supply, pr
    return None

def load_set(path, col):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return {re.sub(r"\D", "", r.get(col, ""))[-10:] for r in csv.DictReader(f)}
    except FileNotFoundError:
        return set()

def main(n, skip=0):
    blocked = load_set("sales/do_not_contact.csv", "Phone_or_Email") | load_set("sales/tracker.csv", "Contact")
    with open("sales/buyer_targets.csv", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    picks, per_supply = [], {}
    cands = []
    for r in rows:
        ph = r.get("Phone", "")
        if not re.fullmatch(r"[6-9]\d{9}", ph) or ph in blocked or not region_of(r.get("City", "")):
            continue
        fm = fit(r)
        if fm:
            cands.append((fm[1], -float(r.get("Reviews") or 0), r, fm[0]))
    cands.sort(key=lambda x: (x[0], x[1]))
    for _, _, r, supply in cands[skip:]:
        if per_supply.get(supply, 0) >= max(3, n // 5):   # keep the batch varied
            continue
        per_supply[supply] = per_supply.get(supply, 0) + 1
        picks.append((r, supply))
        if len(picks) >= n:
            break
    md = [f"# WhatsApp batch: {len(picks)} buyers\n",
          "Click a link on your phone or WhatsApp Web, check the text, press Send. ",
          "Then log the contact in `sales/tracker.csv`. When someone says yes, send that region's free sample from `packs/`.\n"]
    out = []
    for i, (r, supply) in enumerate(picks, 1):
        reg = region_of(r["City"])
        msg = (f"Namaste, I'm {SENDER} from {BRAND}. We compile verified lists of fan, motor, cooler and pump "
               f"manufacturers across India, with phone, email, website and products, updated this month.\n\n"
               f"Since {r['Company'].split('|')[0].split(' - ')[0].strip()} supplies {supply}, these manufacturers are your potential customers. "
               f"I can send you 20 manufacturers from {reg} India free, so you can check the quality. Shall I send?")
        link = f"https://wa.me/91{r['Phone']}?text={quote(msg)}"
        md += [f"## {i}. {r['Company']}", f"{r['City']} Â· {r['Buyer_Type']} Â· +91 {r['Phone']} Â· sample: `packs/FREE_SAMPLE_{reg}_20.xlsx`\n",
               f"> {msg.replace(chr(10)+chr(10), chr(10)+'> '+chr(10)+'> ')}\n", f"[Open in WhatsApp]({link})\n"]
        out.append({"No": i, "Company": r["Company"], "City": r["City"], "Region": reg, "Supplies": supply,
                    "Phone": r["Phone"], "Sample_File": f"FREE_SAMPLE_{reg}_20.xlsx", "WhatsApp_Link": link, "Message": msg})
    tag = f"{skip + 1}-{skip + len(picks)}"
    with open(f"sales/messages_batch_{tag}.md", "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    with open(f"sales/messages_batch_{tag}.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys())); w.writeheader(); w.writerows(out)
    print(f"wrote sales/messages_batch_{tag}.md / .csv with {len(picks)} buyers of {len(cands)} good-fit candidates")
    for o in out:
        print(f"{o['No']:>2}. {o['Company'][:48]:48} {o['City']:11} {o['Supplies']}")

if __name__ == "__main__":
    args = sys.argv[1:]
    skip = int(args[args.index("--skip") + 1]) if "--skip" in args else 0
    main(int(args[0]) if args else 20, skip)
