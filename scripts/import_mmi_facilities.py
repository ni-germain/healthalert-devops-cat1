#!/usr/bin/env python3
"""Merge Kigali providers from the public MMI directory into the hospital seed."""

import hashlib
import json
import re
import sys
import unicodedata
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlparse
from urllib.request import Request, urlopen


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SEED_FILE = PROJECT_ROOT / "app" / "seed_data" / "hospitals.json"
MMI_DIRECTORY = "https://www.mmi.gov.rw/partners/private-health-facilities/"
DISTRICTS = {
    "gasabo": "Gasabo",
    "kicukiro": "Kicukiro",
    "nyarugenge": "Nyarugenge",
}
CATEGORIES = {
    "private hospitals": ("Private Hospital", "private-hospitals"),
    "polyclinics": ("Polyclinic", "polyclinics"),
    "general clinics": ("General Clinic", "general-clinics"),
    "specialised clinic": ("Specialized Clinic", "specialised-clinics"),
    "dental clinic": ("Dental Clinic", "dental-clinics"),
}
PHONE_PATTERN = re.compile(r"^[+0-9() .-]{7,32}$")


class DirectoryParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.entries = []
        self.pages = {1}
        self.entry = None
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "a":
            href = attributes.get("href", "")
            query = parse_qs(urlparse(href).query)
            for value in query.get("tx_news_pi1[currentPage]", []):
                if value.isdigit():
                    self.pages.add(int(value))
        if tag == "div":
            if self.entry is None and "name" in attributes.get("class", "").split():
                self.entry = {
                    "category": attributes.get("data-discipline", "").strip(),
                    "text": [],
                }
                self.depth = 1
            elif self.entry is not None:
                self.depth += 1

    def handle_data(self, data):
        if self.entry is not None and data.strip():
            self.entry["text"].append(" ".join(data.split()))

    def handle_endtag(self, tag):
        if self.entry is not None and tag == "div":
            self.depth -= 1
            if self.depth == 0:
                self.entries.append(self.entry)
                self.entry = None


def parse_page(html):
    parser = DirectoryParser()
    parser.feed(html)
    return parser.entries, parser.pages


def _fetch_page(page):
    url = MMI_DIRECTORY
    if page > 1:
        url += "?" + urlencode(
            {
                "tx_news_pi1[controller]": "News",
                "tx_news_pi1[currentPage]": page,
            }
        )
    request = Request(
        url,
        headers={
            "User-Agent": "HealthAlert public-facility directory updater",
            "Accept": "text/html",
        },
    )
    with urlopen(request, timeout=30) as response:
        if response.status != 200:
            raise RuntimeError(f"MMI directory page {page} returned HTTP {response.status}.")
        return response.read().decode("utf-8", "replace")


def _normalize(value):
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())


def _identity(record):
    return (
        _normalize(record.get("name", "")),
        _normalize(record.get("district", "")),
        _normalize(record.get("sector") or ""),
    )


def _record_id(name, district, sector):
    key = "|".join((_normalize(name), _normalize(district), _normalize(sector or "")))
    slug = re.sub(r"[^a-z0-9]+", "-", _normalize(name)).strip("-")[:38]
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]
    return f"rw-provider-{slug}-{digest}"


def _parse_provider(entry, checked_at):
    text = entry["text"]
    if len(text) < 3:
        return None
    category = entry["category"].casefold()
    if category not in CATEGORIES:
        return None
    location = next(
        (
            line
            for line in text[1:]
            if " - " in line
            and line.split(" - ", 1)[0].strip().casefold() in DISTRICTS
        ),
        None,
    )
    if location is None:
        return None
    raw_district, sector = map(str.strip, location.split(" - ", 1))
    name = text[0].strip()
    if not name or len(name) > 160:
        return None
    district = DISTRICTS[raw_district.casefold()]
    facility_type, category_path = CATEGORIES[category]
    phone = next(
        (
            line.split(":", 1)[1].strip()
            for line in text
            if line.casefold().startswith("tel")
            and ":" in line
            and PHONE_PATTERN.fullmatch(line.split(":", 1)[1].strip())
        ),
        None,
    )
    source_url = urljoin(MMI_DIRECTORY, category_path)
    return {
        "hospital_id": _record_id(name, district, sector),
        "name": name,
        "facility_type": facility_type,
        "facility_category": entry["category"],
        "district": district,
        "sector": sector or None,
        "cell": None,
        "physical_address": None,
        "website": None,
        "source_url": source_url,
        "source_name": "Rwanda Military Medical Insurance private health facility directory",
        "source_checked_at": checked_at,
        "verification_status": "institutional_provider_directory",
        "verification_note": (
            "Listed in the MMI private health facility directory. This listing does not "
            "independently confirm current operating status or healthcare-facility licensure."
        ),
        "location_source_url": source_url,
        "contact_phone": phone,
        "contact_label": "MMI directory contact" if phone else None,
        "contact_source_url": source_url if phone else None,
        "services": [],
        "services_source_url": None,
        "operating_status": None,
        "operating_status_source_url": None,
        "created_at": checked_at,
    }


def collect_mmi_facilities(checked_at=None):
    checked_at = checked_at or datetime.now(timezone.utc).date().isoformat()
    first_page, pages = parse_page(_fetch_page(1))
    entries = list(first_page)
    max_page = max(pages)
    for page in range(2, max_page + 1):
        page_entries, _ = parse_page(_fetch_page(page))
        entries.extend(page_entries)

    facilities = []
    seen = set()
    for entry in entries:
        record = _parse_provider(entry, checked_at)
        if record is None:
            continue
        identity = _identity(record)
        if identity in seen:
            continue
        seen.add(identity)
        facilities.append(record)
    return facilities, len(entries)


def merge_facilities(existing, additions):
    merged = list(existing)
    seen_ids = {row.get("hospital_id") for row in merged}
    seen_identities = {_identity(row) for row in merged}
    inserted = 0
    for record in additions:
        identity = _identity(record)
        if record["hospital_id"] in seen_ids or identity in seen_identities:
            continue
        merged.append(record)
        seen_ids.add(record["hospital_id"])
        seen_identities.add(identity)
        inserted += 1
    return merged, inserted


def main():
    try:
        providers, source_count = collect_mmi_facilities()
        with SEED_FILE.open(encoding="utf-8") as source:
            current = json.load(source)
        if not isinstance(current, list):
            raise ValueError("The directory seed must contain a JSON array.")
        merged, inserted = merge_facilities(current, providers)
        temporary = SEED_FILE.with_suffix(".json.tmp")
        with temporary.open("w", encoding="utf-8") as output:
            json.dump(merged, output, ensure_ascii=False, indent=2)
            output.write("\n")
        temporary.replace(SEED_FILE)
        counts = {
            district: sum(row.get("district") == district for row in merged)
            for district in DISTRICTS.values()
        }
        print(
            f"MMI source entries scanned: {source_count}; "
            f"eligible Kigali providers: {len(providers)}; added: {inserted}; "
            f"directory total: {len(merged)}"
        )
        print("District counts: " + ", ".join(f"{key}={value}" for key, value in counts.items()))
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Directory import failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
