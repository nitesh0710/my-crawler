"""Write personalised first-contact WhatsApp DRAFTS with click-to-open wa.me links. Nothing is sent.

Usage: python make_messages.py <leads.csv> [--count 20] [--skip 0] [--out messages]
                               [--template examples/message_template.txt] [--settings settings.local.json]
                               [--do-not-contact do_not_contact.csv] [--tracker tracker.csv]

<leads.csv> is any CSV with Company and Phone (City, Trade/Buyer_Type, Reviews optional), e.g. the enriched file.
Sender and brand come from settings.local.json (copy settings.example.json) or the SENDER_NAME / BRAND_NAME
environment variables. Template placeholders: {sender} {brand} {company} {city} {region} {trade}.
Contacts listed in the do-not-contact or tracker CSV (any column holding the number) are skipped.
"""
import argparse, csv, json, os, re
from urllib.parse import quote

from deps import fail
from make_packs import region_of

HERE = os.path.dirname(os.path.abspath(__file__))


def load_settings(path):
    s = {"sender_name": "", "brand_name": "", "country_code": "91"}
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8-sig") as f:
            s.update({k: str(v) for k, v in json.load(f).items()})
    s["sender_name"] = os.environ.get("SENDER_NAME") or s["sender_name"] or "Your Name"
    s["brand_name"] = os.environ.get("BRAND_NAME") or s["brand_name"] or "Your Agency"
    return s


def blocked_numbers(*paths):
    out = set()
    for p in paths:
        if p and os.path.isfile(p):
            with open(p, encoding="utf-8-sig", newline="") as f:
                for row in csv.reader(f):
                    for cell in row:
                        d = re.sub(r"\D", "", cell)
                        if len(d) >= 10:
                            out.add(d[-10:])
    return out


def mobile(phone, cc):
    d = re.sub(r"\D", "", phone or "")
    if cc == "91":
        d = d[-10:] if len(d) >= 10 else d
        return d if re.fullmatch(r"[6-9]\d{9}", d) else ""
    return d if 8 <= len(d) <= 15 else ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("leads"); ap.add_argument("--count", type=int, default=20); ap.add_argument("--skip", type=int, default=0)
    ap.add_argument("--out", default="messages")
    ap.add_argument("--template", default=os.path.join(HERE, "examples", "message_template.txt"))
    ap.add_argument("--settings", default=os.path.join(HERE, "settings.local.json"))
    ap.add_argument("--do-not-contact", default="do_not_contact.csv"); ap.add_argument("--tracker", default="tracker.csv")
    a = ap.parse_args()
    for p in (a.leads, a.template):
        if not os.path.isfile(p):
            fail(f"file not found: {p}")
    s = load_settings(a.settings)
    with open(a.template, encoding="utf-8-sig") as f:
        template = f.read().strip()
    with open(a.leads, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if rows and not {"Company", "Phone"} <= set(rows[0]):
        fail(f"{a.leads} needs Company and Phone columns")
    blocked = blocked_numbers(a.do_not_contact, a.tracker)
    cands, seen = [], set()
    for r in rows:
        ph = mobile(r.get("Phone"), s["country_code"])
        if not ph or ph[-10:] in blocked or ph in seen:
            continue
        seen.add(ph)
        cands.append((ph, r))
    cands.sort(key=lambda x: -float(x[1].get("Reviews") or 0))    # stable: keeps file order otherwise
    picks = cands[a.skip: a.skip + a.count]
    os.makedirs(a.out, exist_ok=True)
    tag = f"{a.skip + 1}-{a.skip + len(picks)}"
    md = [f"# WhatsApp drafts: {len(picks)} contacts\n",
          "Drafts only. Open a link, read the text, edit if needed and press Send yourself. "
          "Then add the number to your tracker so it is not drafted again.\n"]
    out = []
    for i, (ph, r) in enumerate(picks, 1):
        company = r["Company"].split("|")[0].split(" - ")[0].strip()
        vals = {"sender": s["sender_name"], "brand": s["brand_name"], "company": company,
                "city": r.get("City", ""), "region": region_of(r.get("City", "")) or r.get("City", ""),
                "trade": r.get("Trade") or r.get("Buyer_Type") or "your products"}
        try:
            msg = template.format(**vals)
        except KeyError as e:
            fail(f"unknown placeholder {e} in {a.template}")
        link = f"https://wa.me/{s['country_code']}{ph}?text={quote(msg)}" if len(ph) == 10 else f"https://wa.me/{ph}?text={quote(msg)}"
        md += [f"## {i}. {r['Company']}", f"{r.get('City', '')} · +{s['country_code']} {ph}\n",
               "> " + msg.replace("\n", "\n> ") + "\n", f"[Open in WhatsApp]({link})\n"]
        out.append({"No": i, "Company": r["Company"], "City": r.get("City", ""), "Phone": ph,
                    "WhatsApp_Link": link, "Message": msg})
    with open(os.path.join(a.out, f"messages_{tag}.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    with open(os.path.join(a.out, f"messages_{tag}.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["No", "Company", "City", "Phone", "WhatsApp_Link", "Message"])
        w.writeheader(); w.writerows(out)
    print(f"wrote {len(picks)} drafts of {len(cands)} contactable rows -> {os.path.join(a.out, 'messages_' + tag)}.md/.csv (nothing sent)")


if __name__ == "__main__":
    main()
