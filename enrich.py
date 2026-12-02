"""Enrich a Google Maps lead CSV by crawling each company's own website with Crawl4AI.

Usage:
    .venv\\Scripts\\python.exe enrich.py <input.csv> <output_basename> [--limit N]

Adds: Email, Email_Valid (MX), Extra_Phones, GSTIN, Products, Page_Title,
LinkedIn, Facebook, Instagram, Contact_Page, Website_Type, Website_Status.
Writes <output_basename>.csv and <output_basename>.xlsx (with an About sheet).
Respects robots.txt. Directory/marketplace links (IndiaMART, JustDial...) are not crawled.
"""
import argparse, asyncio, csv, re, sys
from datetime import date
from urllib.parse import urlparse, urljoin

from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig, CacheMode

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?0?([6-9]\d{4}[\s-]?\d{5})(?!\d)")
GST_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
BAD_EMAIL = re.compile(r"\.(png|jpe?g|gif|webp|svg|css|js)$|example\.|sentry|wixpress|domain\.com|yourmail|email\.com|acme\.com|test@|user@|name@|yourname|xyz\.com|abc\.com|company\.com|@2x", re.I)
DIRECTORIES = ("indiamart.", "justdial.", "tradeindia.", "facebook.", "instagram.", "linkedin.",
               "exportersindia.", "google.", "wa.me", "whatsapp.", "youtube.", "sulekha.", "dial4trade.")
CONTACT_HINT = re.compile(r"contact|about|reach|enquir|inquir", re.I)
PRODUCT_HINT = re.compile(r"product|range|catalog", re.I)

_mx_cache = {}
def mx_ok(domain):
    if domain in _mx_cache:
        return _mx_cache[domain]
    try:
        import dns.resolver
        ok = len(dns.resolver.resolve(domain, "MX", lifetime=6)) > 0
    except Exception:
        ok = False
    _mx_cache[domain] = ok
    return ok

def norm_phone(p):
    d = re.sub(r"\D", "", p)
    return d[-10:] if len(d) >= 10 and d[-10] in "6789" else ""

def site_type(url):
    if not url:
        return "none"
    host = urlparse(url).netloc.lower()
    return "directory" if any(d in host for d in DIRECTORIES) else "own"

def pick_emails(text, site_host):
    found = []
    for e in EMAIL_RE.findall(text or ""):
        e = e.strip(".").lower()
        if BAD_EMAIL.search(e) or e in found:
            continue
        found.append(e)
    # prefer emails on the company's own domain, then common providers
    base = site_host.replace("www.", "")
    found.sort(key=lambda e: (0 if e.split("@")[1].endswith(base) else 1, len(e)))
    return found[:3]

SOCIAL_OK = {
    "linkedin.com": re.compile(r"linkedin\.com/(company|in|school)/[^/?#]+", re.I),
    "facebook.com": re.compile(r"facebook\.com/(?!sharer|share|dialog|plugins|tr\b)[A-Za-z0-9.\-]{3,}", re.I),
    "instagram.com": re.compile(r"instagram\.com/(?!p/|share)[A-Za-z0-9._]{3,}", re.I),
}
def social(links, key):
    pat = SOCIAL_OK[key]
    for l in links:
        if pat.search(l or ""):
            return l.split("?")[0]
    return ""

SIZE_RE = re.compile(r"(?:Total\s+)?Number\s+of\s+Employees\W{0,10}((?:Upto|Up to|Below)?\s*\d[\d,]*\s*(?:to\s*\d[\d,]*)?\s*People)", re.I)

async def crawl_site(crawler, url, cfg):
    """Crawl homepage + up to 2 contact/product pages. Returns combined html, markdown, links, title."""
    pages, html, md, ext_links, title, desc, contact = [url], "", "", [], "", "", ""
    res = await crawler.arun(url=url, config=cfg)
    if not res.success and "robots" not in (res.error_message or "").lower():
        # retry once in stealth mode (anti-bot / slow JS sites)
        res = await crawler.arun(url=url, config=cfg.clone(magic=True, simulate_user=True,
                                                         override_navigator=True, page_timeout=45000))
    if not res.success:
        return None, (res.error_message or "failed")[:80]
    html += res.html or ""
    md += str(res.markdown or "")
    meta = res.metadata or {}
    title, desc = (meta.get("title") or "").strip(), (meta.get("description") or "").strip()
    internal = [l.get("href", "") for l in (res.links or {}).get("internal", [])]
    ext_links += [l.get("href", "") for l in (res.links or {}).get("external", [])]
    extra = []
    for href in internal:
        if CONTACT_HINT.search(href) and not contact:
            contact = urljoin(url, href); extra.append(contact)
        elif PRODUCT_HINT.search(href) and len(extra) < 2 and href not in extra:
            extra.append(urljoin(url, href))
    for u in extra[:2]:
        r = await crawler.arun(url=u, config=cfg)
        if r.success:
            html += r.html or ""
            md += "\n" + str(r.markdown or "")
            ext_links += [l.get("href", "") for l in (r.links or {}).get("external", [])]
    return dict(html=html, md=md, links=ext_links, title=title, desc=desc, contact=contact), "ok"

def products_from(md, title, desc, company=""):
    heads = re.findall(r"^#{1,4}\s+(.{3,60})$", md, re.M)
    junk = re.compile(r"welcome|contact|about|home|menu|login|cart|follow|copyright|address|testimonial|why|our team|news|blog"
                      r"|our products|view (complete|all|more)|nature of business|number of employees|people|location|"
                      r"^manufacturer$|enquiry|get (a )?quote|gst|year of|legal status|annual turnover|brand of|"
                      r"engineering|leading|solutions$|quick links|useful links|categories|gallery|certificat", re.I)
    cname = re.sub(r"\W", "", company.lower())[:12]
    items = []
    for h in heads:
        h = re.sub(r"[\[\]\(\)*_#]|https?://\S+", "", h).strip()
        if cname and cname in re.sub(r"\W", "", h.lower()):
            continue
        if h and not junk.search(h) and h.lower() not in (i.lower() for i in items):
            items.append(h)
    out = "; ".join(items[:6])
    return out or desc[:150] or title[:150]

async def enrich_row(row, crawler, cfg, sem):
    url = (row.get("Website") or "").strip()
    row.update(Email="", Email_Valid="", Extra_Phones="", GSTIN="", Products="", Page_Title="",
               LinkedIn="", Facebook="", Instagram="", Contact_Page="", Employees="",
               Website_Type=site_type(url), Website_Status="")
    if row["Website_Type"] != "own":
        row["Website_Status"] = "not crawled (" + row["Website_Type"] + ")"
        return row
    async with sem:
        try:
            data, status = await asyncio.wait_for(crawl_site(crawler, url, cfg), timeout=90)
        except Exception as e:
            data, status = None, type(e).__name__
    row["Website_Status"] = status
    if not data:
        return row
    host = urlparse(url).netloc.lower()
    text = data["html"] + "\n" + data["md"]
    mails = pick_emails(re.sub(r"mailto:", " ", text), host)
    row["Email"] = ", ".join(mails)
    if mails:
        row["Email_Valid"] = "yes" if mx_ok(mails[0].split("@")[1]) else "no"
    phones = {norm_phone(m) for m in PHONE_RE.findall(data["md"])} - {"", row.get("Phone", "")}
    row["Extra_Phones"] = ", ".join(sorted(phones)[:3])
    g = GST_RE.findall(text)
    row["GSTIN"] = g[0] if g else ""
    row["Page_Title"] = data["title"][:120]
    row["Products"] = products_from(data["md"], data["title"], data["desc"], row.get("Company", ""))
    sz = SIZE_RE.search(data["md"])
    row["Employees"] = re.sub(r"\s+", " ", sz.group(1)).strip() if sz else ""
    row["LinkedIn"] = social(data["links"], "linkedin.com")
    row["Facebook"] = social(data["links"], "facebook.com")
    row["Instagram"] = social(data["links"], "instagram.com")
    row["Contact_Page"] = data["contact"]
    return row

def write_outputs(rows, base, fields):
    with open(base + ".csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore"); w.writeheader(); w.writerows(rows)
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook(); ws = wb.active; ws.title = "Leads"
    ws.append(fields)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="0C7A63")
    for r in rows:
        ws.append([r.get(k, "") for k in fields])
    ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = min(45, max(10, max(len(str(c.value or "")) for c in col[:60]) + 2))
    about = wb.create_sheet("About")
    n = len(rows)
    stats = [
        ("Lead list", base.split("\\")[-1]),
        ("Data date", date.today().isoformat()),
        ("Total leads", n),
        ("With email", sum(1 for r in rows if r.get("Email"))),
        ("With MX-verified email", sum(1 for r in rows if r.get("Email_Valid") == "yes")),
        ("With own website", sum(1 for r in rows if r.get("Website_Type") == "own")),
        ("With GSTIN", sum(1 for r in rows if r.get("GSTIN"))),
        ("", ""),
        ("Fields", "Company, Phone, City, Trade = from public business listings."),
        ("", "Email, GSTIN, Products, social links = from the company's own website."),
        ("", "Email_Valid = the email domain accepts mail (MX record). Not a mailbox guarantee."),
        ("Use", "Business-to-business contact only. Remove any contact who asks to opt out."),
    ]
    for s in stats:
        about.append(list(s))
    about.column_dimensions["A"].width = 26; about.column_dimensions["B"].width = 80
    wb.save(base + ".xlsx")

async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input"); ap.add_argument("output")
    ap.add_argument("--limit", type=int, default=0); ap.add_argument("--concurrency", type=int, default=4)
    a = ap.parse_args()
    with open(a.input, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    for r in rows:  # source file stores Google rating in "Category"
        if "Category" in r and re.fullmatch(r"\d(\.\d)?", (r.get("Category") or "").strip()):
            r["Rating"] = r.pop("Category")
        r["Trade"] = r.pop("Query", r.get("Trade", ""))
    if a.limit:
        rows = rows[: a.limit]
    sem = asyncio.Semaphore(a.concurrency)
    bcfg = BrowserConfig(headless=True, verbose=False)
    cfg = CrawlerRunConfig(cache_mode=CacheMode.BYPASS, page_timeout=30000, check_robots_txt=True,
                           wait_until="domcontentloaded", verbose=False)
    done = 0
    async with AsyncWebCrawler(config=bcfg) as crawler:
        async def run(r):
            nonlocal done
            out = await enrich_row(r, crawler, cfg, sem)
            done += 1
            print(f"[{done}/{len(rows)}] {r['Company'][:40]:40} {out['Website_Status'][:25]:25} {out['Email'][:40]}", flush=True)
            return out
        rows = await asyncio.gather(*(run(r) for r in rows))
    fields = ["Company", "Trade", "City", "Phone", "Extra_Phones", "Email", "Email_Valid", "Website",
              "Website_Type", "Products", "Employees", "GSTIN", "LinkedIn", "Facebook", "Instagram", "Contact_Page",
              "Rating", "Page_Title", "Website_Status"]
    write_outputs(rows, a.output, fields)
    print("SAVED", a.output + ".csv / .xlsx")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    asyncio.run(main())
