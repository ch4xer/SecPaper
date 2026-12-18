#!/usr/bin/env python3
"""Build the static paper catalog from dblp's publication search API."""

import html
import json
import re
import sys
import time
from http.client import IncompleteRead, RemoteDisconnected
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen


VENUES = {
    "ccs": ("CCS", "CCS"),
    "uss": ("USENIX Security", "USENIX Security Symposium"),
    "sp": ("IEEE S&P", "SP"),
    "ndss": ("NDSS", "NDSS"),
    "dsn": ("DSN", "DSN"),
    "acsac": ("ACSAC", "ACSAC"),
    "raid": ("RAID", "RAID"),
}
API = "https://api.dblp.org/v1/search/publ/api"
NON_PAPER = re.compile(
    r"^(?:preface|front matter|table of contents|keynote(?:s)?|welcome|"
    r"message from|proceedings of|poster(?:s)?|workshop(?:s)?\b|"
    r"(?:\w+\s+)?'\d{2}:.*\bworkshop\b)", re.IGNORECASE
)
OFFICIAL_HOSTS = ("usenix.org", "ndss-symposium.org", "ieee-security.org", "raid-symposium.org")


def valid_url(value):
    if not isinstance(value, str):
        return False
    parsed = urlparse(value)
    return parsed.scheme == "https" and bool(parsed.hostname) and not parsed.path.lower().endswith(".pdf")


def normalize_hit(code, hit, first_year, last_year):
    info = hit.get("info", {})
    try:
        year = int(info.get("year", 0))
    except (ValueError, TypeError):
        return None
    title = html.unescape(re.sub(r"<[^>]*>", "", info.get("title", ""))).strip().rstrip(".")
    if (not first_year <= year <= last_year or info.get("venue") != VENUES[code][1]
            or info.get("type") != "Conference and Workshop Papers"
            or not info.get("key", "").startswith(f"conf/{code}/")
            or not title or NON_PAPER.search(title)
            or re.search(r"\(poster\)", title, re.IGNORECASE)
            or code == "ccs" and re.search(r"\bworkshop\b", title, re.IGNORECASE)):
        return None

    author_values = info.get("authors", {}).get("author", [])
    if not isinstance(author_values, list):
        author_values = [author_values]
    authors = [re.sub(r" \d{4}$", "", html.unescape(a.get("text", a) if isinstance(a, dict) else a))
               for a in author_values]
    links = info.get("ee", [])
    if not isinstance(links, list):
        links = [links]
    links = [link for link in links if valid_url(link)]
    official = next((link for link in links if any(
        urlparse(link).hostname == host or urlparse(link).hostname.endswith("." + host)
        for host in OFFICIAL_HOSTS)), None)
    if official:
        url, link_type = official, "official"
    elif links:
        url, link_type = links[0], "publisher"
    elif info.get("doi"):
        url, link_type = "https://doi.org/" + info["doi"], "publisher"
    else:
        url, link_type = info.get("url", ""), "dblp"
    if not valid_url(url):
        return None
    return {"id": info["key"], "venue": code, "year": year, "title": title,
            "authors": authors, "url": url, "link_type": link_type}


def fetch_json(url):
    request = Request(url, headers={"User-Agent": "SecPaper/1.0 (academic paper index)"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as response:
                return json.load(response)
        except (HTTPError, URLError, TimeoutError, IncompleteRead, RemoteDisconnected) as error:
            if attempt == 2 or isinstance(error, HTTPError) and error.code not in (429, 500, 502, 503, 504):
                raise
            time.sleep(2 ** attempt)


def fetch_venue(code, first_year, last_year):
    query = f"stream:conf/{code}: year:" + "|".join(map(str, range(first_year, last_year + 1)))
    hits = []
    offset = 0
    while True:
        url = API + "?" + urlencode({"q": query, "h": 1000, "f": offset, "format": "json"})
        page = fetch_json(url)["result"]["hits"]
        items = page.get("hit", [])
        if isinstance(items, dict):
            items = [items]
        hits.extend(items)
        offset += len(items)
        if not items or offset >= int(page["@total"]):
            if offset < int(page["@total"]):
                raise RuntimeError(f"Incomplete dblp response for {code}: {offset}/{page['@total']}")
            return hits


def build_catalog(venue_hits, current_year):
    first_year = current_year - 9
    papers = {}
    for code, hits in venue_hits.items():
        for hit in hits:
            paper = normalize_hit(code, hit, first_year, current_year)
            if paper:
                papers[paper["id"]] = paper
    return {"updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "years": list(range(current_year, first_year - 1, -1)),
            "venues": [{"id": code, "name": name} for code, (name, _) in VENUES.items()],
            "papers": sorted(papers.values(), key=lambda p: (-p["year"], p["venue"], p["title"].lower()))}


def decode_abstract(index):
    if not isinstance(index, dict) or not index:
        return None
    words = []
    for word, positions in index.items():
        if not isinstance(word, str) or not isinstance(positions, list):
            return None
        for position in positions:
            if not isinstance(position, int) or position < 0:
                return None
            words.append((position, word))
    words.sort()
    if any(position != number for number, (position, _) in enumerate(words)):
        return None
    return " ".join(word for _, word in words)


def collect_abstracts(papers, cached, get_json=fetch_json):
    abstracts = {paper["id"]: cached[paper["id"]] for paper in papers
                 if isinstance(cached.get(paper["id"]), str) and cached[paper["id"]]}
    # shortcut: Official links without a DOI remain unmatched; add verified title matching if broader coverage is needed.
    by_doi = {paper["url"].removeprefix("https://doi.org/").lower(): paper["id"]
              for paper in papers if paper["id"] not in abstracts
              and paper["url"].startswith("https://doi.org/")}
    dois = list(by_doi)
    for offset in range(0, len(dois), 50):
        batch = dois[offset:offset + 50]
        url = "https://api.openalex.org/works?" + urlencode({
            "filter": "doi:" + "|".join(batch), "per_page": 50,
            "select": "doi,abstract_inverted_index"})
        try:
            works = get_json(url)["results"]
        except (HTTPError, URLError, TimeoutError, IncompleteRead, RemoteDisconnected, ValueError, KeyError) as error:
            print(f"OpenAlex abstract batch skipped: {error}", file=sys.stderr)
            continue
        for work in works:
            doi = (work.get("doi") or "").removeprefix("https://doi.org/").lower()
            abstract = decode_abstract(work.get("abstract_inverted_index"))
            if doi in by_doi and abstract:
                abstracts[by_doi[doi]] = abstract
    return abstracts


def main():
    current_year = date.today().year
    venue_hits = {}
    for code in VENUES:
        venue_hits[code] = fetch_venue(code, current_year - 9, current_year)
        if not venue_hits[code]:
            raise RuntimeError(f"No dblp records for {code}")
        print(f"{code}: {len(venue_hits[code])} source records", file=sys.stderr)
    catalog = build_catalog(venue_hits, current_year)
    path = Path(__file__).resolve().parents[1] / "site" / "data.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    abstract_path = path.with_name("abstracts.json")
    cached = json.loads(abstract_path.read_text(encoding="utf-8")) if abstract_path.exists() else {}
    abstracts = collect_abstracts(catalog["papers"], cached)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(catalog, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(path)
    temporary = abstract_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(abstracts, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(abstract_path)
    print(f"Wrote {len(catalog['papers'])} papers to {path}", file=sys.stderr)
    print(f"Wrote {len(abstracts)} abstracts to {abstract_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
