"""Enrich a company CSV by visiting each company's own website.

Usage:
    python enrich.py <input.csv> <output_basename> [--limit 200] [--concurrency 3]
                     [--timeout 15] [--max-pages 3] [--no-mx] [--browser auto|off] [--ignore-robots]

Input needs a Company and a Website column (Phone, City, Trade/Query, Rating optional).
Adds: Email, Email_Valid (MX), Extra_Phones, GSTIN, Products, Employees, Page_Title,
LinkedIn, Facebook, Instagram, Contact_Page, Website_Type, Website_Status.
Writes <output_basename>.csv and <output_basename>.xlsx (with an About sheet). Never modifies the input.
Respects robots.txt. Directory/marketplace links (IndiaMART, JustDial...) are not crawled.
"""
import argparse, asyncio, csv, os, re, sys, time
from datetime import date
from urllib.parse import urlparse

from deps import require, fail

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
from markets import country, phone, phonenumbers

GST_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
BAD_EMAIL = re.compile(r"\.(png|jpe?g|gif|webp|svg|css|js)$|example\.(com|org|net)$|sentry|wixpress|domain\.com|yourmail|"
                       r"email\.com|acme\.com|test@|user@|name@|yourname|xyz\.com|abc\.com|company\.com|@2x", re.I)
DIRECTORIES = ("indiamart.", "justdial.", "tradeindia.", "facebook.", "instagram.", "linkedin.",
               "exportersindia.", "google.", "wa.me", "whatsapp.", "youtube.", "sulekha.", "dial4trade.")
CONTACT_HINT = re.compile(r"contact|about|reach|enquir|inquir", re.I)
PRODUCT_HINT = re.compile(r"product|range|catalog", re.I)
SIZE_RE = re.compile(r"(?:Total\s+)?Number\s+of\s+Employees\W{0,10}((?:Upto|Up to|Below)?\s*\d[\d,]*\s*(?:to\s*\d[\d,]*)?\s*People)", re.I)
FIELDS = ["Company", "Country", "Trade", "City", "Phone", "Extra_Phones", "Email", "Email_Valid", "Website",
          "Website_Type", "Products", "Employees", "GSTIN", "LinkedIn", "Facebook", "Instagram", "Contact_Page",
          "Rating", "Page_Title", "Website_Status"]
ALIASES = {"country": "Country","company": "Company", "name": "Company", "company name": "Company", "title": "Company",
           "website": "Website", "url": "Website", "web site": "Website", "site": "Website",
           "phone": "Phone", "mobile": "Phone", "city": "City", "trade": "Trade", "query": "Trade",
           "rating": "Rating", "category": "Category"}

_mx_cache = {}
def mx_ok(domain):
    if domain in _mx_cache:
        return _mx_cache[domain]
    try:
        import dns.resolver
        ok = len(dns.resolver.resolve(domain, "MX", lifetime=5)) > 0
    except Exception:
        ok = False
    _mx_cache[domain] = ok
    return ok


def site_type(url):
    if not url:
        return "none"
    host = urlparse(url if "://" in url else "http://" + url).netloc.lower()
    return "directory" if any(d in host for d in DIRECTORIES) else "own"


def pick_emails(text, site_host):
    found = []
    for e in EMAIL_RE.findall(text or ""):
        e = e.strip(".").lower()
        if BAD_EMAIL.search(e) or e in found:
            continue
        found.append(e)
    base = site_host.replace("www.", "")
    found.sort(key=lambda e: (0 if base and e.split("@")[1].endswith(base) else 1, len(e)))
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


JUNK_HEAD = re.compile(r"welcome|contact|about|home|menu|login|cart|follow|copyright|address|testimonial|why|our team|news|blog"
                       r"|our products|view (complete|all|more)|nature of business|number of employees|people|location|"
                       r"^manufacturer$|enquiry|get (a )?quote|gst|year of|legal status|annual turnover|brand of|"
                       r"engineering|leading|solutions$|quick links|useful links|categories|gallery|certificat", re.I)
def products_from(headings, title, desc, company=""):
    cname = re.sub(r"\W", "", company.lower())[:12]
    items = []
    for h in headings:
        h = re.sub(r"[\[\]\(\)*_#]|https?://\S+", "", h).strip()
        if not (3 <= len(h) <= 60):
            continue
        if cname and cname in re.sub(r"\W", "", h.lower()):
            continue
        if not JUNK_HEAD.search(h) and h.lower() not in (i.lower() for i in items):
            items.append(h)
    return "; ".join(items[:6]) or desc[:150] or title[:150]


async def crawl_site(fetcher, website, max_pages):
    """Homepage + up to max_pages-1 contact/product pages. Returns (data, status)."""
    from fetcher import FetchError
    try:
        home = await fetcher.fetch_home(website)
    except FetchError as e:
        return None, str(e)[:80]
    pages, contact, extra = [home], "", []
    for href, label in home.internal:
        probe = href + " " + label
        if CONTACT_HINT.search(probe) and not contact:
            contact = href; extra.insert(0, href)
        elif PRODUCT_HINT.search(probe) and href not in extra:
            extra.append(href)
    seen = {home.url.rstrip("/")}
    for u in extra:
        if len(pages) >= max_pages:
            break
        if u.rstrip("/") in seen:
            continue
        seen.add(u.rstrip("/"))
        try:
            pages.append(await fetcher.fetch(u))
        except FetchError:
            pass
    data = dict(html="\n".join(p.html for p in pages), text="\n".join(p.text for p in pages),
                headings=[h for p in pages for h in p.headings], mailto=[m for p in pages for m in p.mailto],
                links=[l for p in pages for l in p.external], title=home.title, desc=home.description,
                contact=contact, host=urlparse(home.url).hostname or "")
    if home.rendered:
        status = "ok (browser)"
    elif home.js_needed:
        why = "off" if fetcher.browser_mode == "off" else "render failed" if fetcher.browser_available else "not installed"
        status = f"ok (JavaScript page, browser {why})"
    else:
        status = "ok"
    return data, status


async def enrich_row(row, fetcher, sem, max_pages, check_mx):
    row["Country"] = country(row.get("Country")).alpha_2
    url = (row.get("Website") or "").strip()
    row.update(Email="", Email_Valid="", Extra_Phones="", GSTIN="", Products="", Page_Title="",
               LinkedIn="", Facebook="", Instagram="", Contact_Page="", Employees="",
               Website_Type=site_type(url), Website_Status="")
    if row["Website_Type"] != "own":
        row["Website_Status"] = "not crawled (" + row["Website_Type"] + ")"
        return row
    async with sem:
        try:
            data, status = await asyncio.wait_for(crawl_site(fetcher, url, max_pages),
                                                  timeout=fetcher.timeout * (max_pages + 2) * 2)
        except asyncio.TimeoutError:
            data, status = None, "timeout"
        except Exception as e:                   # never let one site stop the run
            data, status = None, "error: " + type(e).__name__
    row["Website_Status"] = status
    if not data:
        return row
    text = data["html"] + "\n" + data["text"] + "\n" + " ".join(data["mailto"])
    mails = pick_emails(re.sub(r"mailto:", " ", text), data["host"])
    row["Email"] = ", ".join(mails)
    if mails:
        row["Email_Valid"] = ("yes" if mx_ok(mails[0].split("@")[1]) else "no") if check_mx else "unchecked"
    matches = phonenumbers.PhoneNumberMatcher(data["text"], row["Country"], leniency=phonenumbers.Leniency.POSSIBLE)
    phones = {phone(m.raw_string, row["Country"]) for m in matches} - {"", phone(row.get("Phone"), row["Country"])}
    row["Extra_Phones"] = ", ".join(sorted(phones)[:3])
    g = GST_RE.findall(data["text"]) or GST_RE.findall(data["html"])
    row["GSTIN"] = g[0] if g and row["Country"] == "IN" else ""
    row["Page_Title"] = data["title"][:120]
    row["Products"] = products_from(data["headings"], data["title"], data["desc"], row.get("Company", ""))
    sz = SIZE_RE.search(data["text"])
    row["Employees"] = re.sub(r"\s+", " ", sz.group(1)).strip() if sz else ""
    row["LinkedIn"] = social(data["links"], "linkedin.com")
    row["Facebook"] = social(data["links"], "facebook.com")
    row["Instagram"] = social(data["links"], "instagram.com")
    row["Contact_Page"] = data["contact"]
    return row


def write_outputs(rows, base, fields=FIELDS):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    os.makedirs(os.path.dirname(os.path.abspath(base)), exist_ok=True)
    with open(base + ".csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore"); w.writeheader(); w.writerows(rows)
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
    for s in [
        ("Lead list", os.path.basename(base)),
        ("Data date", date.today().isoformat()),
        ("Total leads", len(rows)),
        ("With email", sum(1 for r in rows if r.get("Email"))),
        ("With MX-verified email", sum(1 for r in rows if r.get("Email_Valid") == "yes")),
        ("With own website", sum(1 for r in rows if r.get("Website_Type") == "own")),
        ("With GSTIN", sum(1 for r in rows if r.get("GSTIN"))),
        ("", ""),
        ("Fields", "Company, Phone, City, Trade = from your input / public business listings."),
        ("", "Email, GSTIN, Products, social links = from the company's own website."),
        ("", "Email_Valid = the email domain accepts mail (MX record). Not a mailbox guarantee."),
        ("Use", "Business-to-business contact only. Remove any contact who asks to opt out."),
    ]:
        about.append(list(s))
    about.column_dimensions["A"].width = 26; about.column_dimensions["B"].width = 80
    wb.save(base + ".xlsx")


def read_input(path):
    if not os.path.isfile(path):
        fail(f"input file not found: {path}")
    with open(path, encoding="utf-8-sig", newline="") as f:
        rd = csv.DictReader(f)
        heads = rd.fieldnames or []
        rows = []
        for r in rd:
            n = {}
            for k, v in r.items():
                if k is None:
                    continue
                key = ALIASES.get(k.strip().lower(), k.strip())
                if not n.get(key):
                    n[key] = (v or "").strip()
            rows.append(n)
    keys = {ALIASES.get(h.strip().lower(), h.strip()) for h in heads}
    if not {"Company", "Website"} <= keys:
        fail(f"{path} needs columns Company and Website (found: {', '.join(heads) or 'none'})")
    for r in rows:
        if re.fullmatch(r"\d(\.\d+)?", r.get("Category", "")):   # Maps rating stored as Category
            r["Rating"] = r.pop("Category")
    return [r for r in rows if r.get("Company")]


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input"); ap.add_argument("output", help="output path without extension")
    ap.add_argument("--limit", type=int, default=200, help="max rows to process (0 = all), default 200")
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--timeout", type=float, default=15.0, help="seconds per request")
    ap.add_argument("--max-pages", type=int, default=3, help="pages per company incl. homepage")
    ap.add_argument("--no-mx", action="store_true", help="skip the email-domain MX check")
    ap.add_argument("--browser", choices=["auto", "off"], default="auto",
                    help="auto: render JavaScript-only pages with Playwright if installed")
    ap.add_argument("--ignore-robots", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    require("httpx", "bs4", "openpyxl", "dns")
    from fetcher import Fetcher
    if os.path.abspath(a.output + ".csv") == os.path.abspath(a.input):
        fail("output would overwrite the input file; choose another output name")
    rows = read_input(a.input)
    for r in rows:
        r["Trade"] = r.get("Trade", "")
    if a.limit and len(rows) > a.limit:
        print(f"note: processing the first {a.limit} of {len(rows)} rows (use --limit 0 for all)")
        rows = rows[: a.limit]
    sem = asyncio.Semaphore(max(1, a.concurrency))
    done, t0 = 0, time.perf_counter()
    async with Fetcher(timeout=a.timeout, respect_robots=not a.ignore_robots, browser=a.browser) as fetcher:
        async def run(r):
            nonlocal done
            out = await enrich_row(r, fetcher, sem, max(1, a.max_pages), not a.no_mx)
            done += 1
            print(f"[{done}/{len(rows)}] {r['Company'][:40]:40} {out['Website_Status'][:25]:25} {out['Email'][:40]}", flush=True)
            return out
        rows = list(await asyncio.gather(*(run(r) for r in rows)))
    write_outputs(rows, a.output)
    ok = sum(1 for r in rows if r["Website_Status"].startswith("ok"))
    print(f"SAVED {a.output}.csv / .xlsx | {len(rows)} rows, {ok} sites fetched, "
          f"{sum(1 for r in rows if r['Email'])} with email | {time.perf_counter() - t0:.1f}s")


if __name__ == "__main__":
    asyncio.run(main())
