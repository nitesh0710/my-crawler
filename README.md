# my-crawler

Turn Google Maps searches into a clean, enriched B2B lead list: company, phone, verified email,
website, products, GSTIN, company size and social links, split into regional Excel packs.

Queries are plain text, so any industry or city works.

```
Google Maps search ──> convert_gosom.py ──> merge.py ──> enrich.py ──> clean.py ──> make_packs.py
  (queries.txt)          normalise          de-dupe       crawl each      fix and       regional
                                            phone/domain  website         verify        Excel packs
                                                                          emails
```

## What each step does

| Script | Does |
| --- | --- |
| `convert_gosom.py` | Converts Google Maps scraper CSV output into a simple table (`mfr` mode for companies, `buyers` mode for supplier targets). |
| `merge.py` | Merges several CSVs, de-duplicating by phone, then by website domain. |
| `enrich.py` | Crawls each company's homepage plus up to 2 contact/product pages. Extracts emails (with an MX check), extra phones, GSTIN, products, employee count, LinkedIn/Facebook/Instagram, contact page and site type. Retries blocked sites in stealth mode, respects robots.txt, and skips directory sites (IndiaMART, JustDial...). |
| `clean.py` | Removes placeholder, platform and web-designer emails, fixes encoding junk (`u003e`, `%20`), keeps own-domain or free-provider addresses, re-checks MX. |
| `make_packs.py` | Builds an all-India Excel file, one file per region and a 20-row free sample per region (most complete rows first). |
| `make_messages.py` | Picks best-fit buyers and writes personalised WhatsApp first-contact drafts with click-to-send `wa.me` links. It never sends anything. |

## Setup

Python 3.12:

```bash
pip install -r requirements.txt
crawl4ai-setup            # installs the headless browser
```

Step 1 also needs the `google_maps_scraper` binary from https://github.com/gosom/google-maps-scraper/releases.

## Run

```bash
# 1. Scrape Google Maps (one query per line)
google_maps_scraper -input examples/queries.txt -results data/mfr_raw.csv -depth 1 -c 2 -exit-on-inactivity 3m

# 2. Convert, merge, enrich, clean, pack
python convert_gosom.py mfr data/mfr_raw.csv examples/queries.txt data/mfr.csv
python merge.py data/all.csv data/mfr.csv
python enrich.py data/all.csv output/Leads --concurrency 3      # add --limit 20 for a test run
python clean.py output/Leads.csv
python make_packs.py output/Leads.csv

# 3. Optional: outreach drafts
SENDER_NAME="Your Name" BRAND_NAME="Your Agency" python make_messages.py 20
```

On Windows, `run_pipeline.ps1 -Queries examples\queries.txt` chains step 2. On 8 GB of RAM keep `--concurrency` at 2–3.

## Use responsibly

- Collect business contacts only, from public listings and the companies' own websites.
- Honour opt-outs: `make_messages.py` skips anyone in `sales/do_not_contact.csv`.
- Send outreach by hand and in small numbers, and follow local data-protection and anti-spam law.

## License

MIT
