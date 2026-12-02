# my-crawler

![my-crawler — Global business discovery](assets/banner.webp)

Turn a list of companies (or Google Maps searches) into a clean B2B lead list: company, phone,
email, website, products, GSTIN, company size and social links, exported to CSV and Excel packs.

Built and tested on Windows with Python 3.12. The default workflow uses no paid service.

```
your CSV ─────────────────────────────┐
                                      ├─> merge.py ─> enrich.py ─> clean.py ─> make_packs.py ─> (make_messages.py)
Google Maps queries ─> scraper ─> convert_gosom.py ┘   de-dupe     visit each    fix and      Excel packs      WhatsApp
          (optional, external tool)                                 website       verify                        drafts only
                                                                                  emails
```

## Setup (Windows PowerShell)

```powershell
git clone https://github.com/nitesh0710/my-crawler.git
cd my-crawler
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

If PowerShell refuses to run scripts, run them as `powershell -ExecutionPolicy Bypass -File .\run_pipeline.ps1 ...`.

Optional, for websites that only show content with JavaScript:

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-browser.txt
.venv\Scripts\python.exe -m playwright install chromium
```

## Run

**Default: Google Maps discovery in the United States.** Install the external scraper as described below, then run one of these PowerShell commands. One run targets one country. Use any ISO 3166-1 alpha-2 code. Actual listings depend on Maps coverage.

```powershell
.\run_pipeline.ps1 -Search "industrial pump manufacturers in Cleveland, Ohio" -Name Ohio
.\run_pipeline.ps1 -Country GB -Search "industrial pump manufacturers in Manchester" -Name UK
.\run_pipeline.ps1 -Country IN -Queries .\examples\queries.txt -Name India
```

With no search argument, the runner uses the queries in `examples/queries.txt`. Use one topic per line, optionally with a city and a `{country}` placeholder. The runner inserts the selected country's name into the query or appends it. Use a separate query file or run for each market. The importer excludes listings whose structured address identifies a different country. If the address omits the country, the selected country is assumed.

**1. Demo (offline, about 10 seconds).** Runs the whole pipeline on fictional websites served locally.
All demo companies, domains (`.example`) and phone numbers (`90000 0000x`) are made up; don't send the demo drafts.

```powershell
powershell -ExecutionPolicy Bypass -File .\run_pipeline.ps1 -Demo -Messages
```

**2. Your own company list (CSV mode, no scraper needed):**

```powershell
powershell -ExecutionPolicy Bypass -File .\run_pipeline.ps1 -InputCsv "C:\My Data\companies.csv" -Name MyLeads
```

**3. Google Maps discovery (Maps mode, needs the external scraper, see below):**

```powershell
powershell -ExecutionPolicy Bypass -File .\run_pipeline.ps1 -Mode maps -Queries my_queries.txt -Name MyLeads
```

Useful options: `-Limit 200` (rows enriched, `0` = all), `-Concurrency 3`, `-NoMx` (skip the email-domain
check), `-Browser off`, `-Messages -MessageCount 20`, `-OutDir D:\leads`.
The script stops with a non-zero exit code if any step fails.

## Input CSV format

| Column | Required | Notes |
| --- | --- | --- |
| `Company` | yes | also accepted: `Name`, `Company Name` |
| `Website` | yes (may be empty per row) | `https://acme.com`, `acme.com` or `www.acme.com`; also accepted: `URL`, `Site` |
| `Phone` | no | used for de-duplication and WhatsApp drafts |
| `Country` | no | Two-letter ISO code per row. Defaults to the run country (US). For an older India-only CSV, pass `-Country IN`. |
| `City` | no | used for regional packs |
| `Trade` | no | what the company does; also accepted: `Query` |

UTF-8 with or without BOM (Excel's "CSV UTF-8" works). Header names are case-insensitive.
Example: [`examples/companies.csv`](examples/companies.csv) (fictional companies).
Your input file is never modified.

## Output

Everything for a run goes to `output\<Name>\`:

| File | Contents |
| --- | --- |
| `<Name>.csv`, `<Name>.xlsx` | the enriched, cleaned master list (Excel has an About sheet) |
| `packs\<Name>_All.xlsx` | all rows with a phone or email, most complete first |
| `packs\<Name>_<Region>.xlsx`, `packs\<Name>_Sample_<Region>.xlsx` | per-region packs and 20-row samples (country-code packs worldwide, with regional packs for known Indian cities) |
| `messages\messages_1-20.md/.csv` | WhatsApp drafts with wa.me links (only with `-Messages`) |
| `work\` | intermediate files (merged input, raw Maps results) |

Added columns: `Email`, `Email_Valid` (`yes`/`no` = the domain has an MX record, `unchecked` with `-NoMx`),
`Extra_Phones`, `GSTIN`, `Products`, `Employees`, `LinkedIn`, `Facebook`, `Instagram`, `Contact_Page`,
`Website_Type` (`own`, `directory`, `none`) and `Website_Status` (`ok`, `ok (browser)`, `HTTP 404`,
`domain not found`, `timeout`, `blocked by robots.txt`, ...). A failed website is recorded and the run continues.
Re-running the same input rewrites the same files; nothing is appended.

## How enrichment works

`enrich.py` visits the homepage and up to two linked contact/product pages per company (`fetcher.py`):

- plain HTTP(S) requests with `httpx`, 15 s timeout, 1 retry, max 5 redirects, max 2 MB per page, HTML only
- respects `robots.txt`; never visits directory sites (IndiaMART, JustDial, Facebook...)
- uses the Windows certificate store (`truststore`), so sites with incomplete certificate chains work like in a browser
- if a page is almost empty but full of scripts and Playwright is installed, it is rendered in headless Chromium
- emails are taken from page text, HTML and `mailto:` links, then `clean.py` keeps only addresses on the
  company's own domain or a public mail provider and drops placeholders and web-designer credits

Measured on 20 real Indian manufacturer websites (same input, concurrency 3, MX check on), against the
previous Crawl4AI-based version: 17 vs 10 sites fetched, 11 vs 7 emails, 14 vs 7 contact pages, 36.9 s vs 178.7 s.

## Google Maps mode

Maps mode runs [gosom/google-maps-scraper](https://github.com/gosom/google-maps-scraper), a separate
open-source program that is **not included** in this repository.

1. Download the Windows executable (the release file ending in `windows-amd64.exe`) from
   https://github.com/gosom/google-maps-scraper/releases
2. Save it as `tools\google-maps-scraper.exe` in this folder (ignored by Git), or pass `-ScraperExe <path>`,
   or set the `GMAPS_SCRAPER_EXE` environment variable.
3. Write one search per line in a text file, e.g. `plastic moulding companies in {country}`
   (see [`examples/queries.txt`](examples/queries.txt)).

Phones are normalized to international E.164 format. Use international numbers in shared opt-out lists. GSTIN is extracted for Indian listings.

The runner calls `google-maps-scraper.exe -input <queries> -results <csv> -depth 1 -c 2 -exit-on-inactivity 3m`
with telemetry disabled, then `convert_gosom.py` turns the result into the CSV-mode input. The adapter is
tested against the scraper's CSV format (36/37 columns, `complete_address` JSON, random `input_id`), as produced
by v1.18.3; upstream's latest release is v1.30.1. If a run returns no listings (no results, or Google showed a
CAPTCHA/consent page) the pipeline stops with exit code 4; wait and retry with fewer queries.

Scraping Google Maps may conflict with Google's terms of service. Use it at your own risk, at low volume, or use
CSV mode with lists you are allowed to use.

## WhatsApp drafts

`make_messages.py` (or `-Messages`) writes drafts from `examples/message_template.txt`
(placeholders `{sender} {brand} {company} {city} {region} {trade}`). It never sends anything.
Set your name once by copying `settings.example.json` to `settings.local.json` (ignored by Git), or set
`SENDER_NAME` and `BRAND_NAME`. Numbers in `do_not_contact.csv` or `tracker.csv` in this folder are skipped.

## Troubleshooting

- **`py` is not recognized**: install Python 3.12 from python.org (tick "Add python.exe to PATH" and the launcher),
  or use `python -m venv .venv` instead.
- **`pip install -r requirements-browser.txt` fails with "No such file or directory" on a long path**: Playwright
  has deeply nested files. Clone to a short folder such as `C:\my-crawler`, or enable Windows long paths.
- **Exit code 4 in Maps mode**: the scraper returned no listings (no results, or Google blocked it). CSV mode still works.

## Tests

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Offline end-to-end tests on fictional data: contact-page discovery, a `mailto:`-only email, a duplicate row,
failed and refused websites, robots.txt, BOM input, the Maps adapter, message drafts, the PowerShell runner and
(when Playwright is installed) the browser fallback.

## Use responsibly

Collect business contacts only. Honour opt-outs, send outreach by hand and in small numbers, and follow
local data-protection and anti-spam law (in India, the DPDP Act and TRAI rules).

## Built with

httpx, Beautiful Soup, openpyxl, dnspython, truststore and, optionally, Playwright, installed from PyPI by
`requirements*.txt`. No third-party code is copied into this repository.

## License

MIT
