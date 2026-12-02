"""Country selection, Maps queries and international telephone numbers."""
import argparse
import os
from pathlib import Path

from deps import fail, require

require("phonenumbers", "pycountry")
import phonenumbers
import pycountry


def lookup_country(value):
    aliases = {"UK": "GB", "USA": "US", "SOUTH KOREA": "KR", "NORTH KOREA": "KP",
               "RUSSIA": "RU", "TAIWAN": "TW", "VIETNAM": "VN"}
    value = value.strip()
    try:
        return pycountry.countries.lookup(aliases.get(value.upper(), value))
    except LookupError:
        return None


def country(value=None):
    value = value or os.environ.get("CRAWLER_COUNTRY") or "US"
    result = lookup_country(value)
    if result is None:
        fail(f"Unknown country {value!r}. Use a two-letter ISO country code, for example US, GB or IN.")
    return result


def phone(value, region):
    try:
        parsed = phonenumbers.parse(value or "", region)
    except phonenumbers.NumberParseException:
        return ""
    if not phonenumbers.is_possible_number(parsed):
        return ""
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def scope_query(query, market):
    query = query.strip()
    if not query:
        return ""
    if "{country}" in query:
        return query.replace("{country}", market.name)
    suffix = query.rsplit(",", 1)[-1].strip()
    if suffix.casefold() in {market.name.casefold(), market.alpha_2.lower(), market.alpha_3.lower()}:
        return query
    return f"{query}, {market.name}"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--country", default="US")
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--search")
    source.add_argument("--queries", type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    market = country(args.country)
    if args.queries and args.queries.resolve() == args.out.resolve():
        fail("Query output would overwrite the input file")
    lines = args.queries.read_text(encoding="utf-8-sig").splitlines() if args.queries else [args.search]
    queries = [scope_query(line, market) for line in lines if line.strip()]
    args.out.write_text("".join(q + "\n" for q in queries), encoding="utf-8")
