#!/usr/bin/env python3
"""Build the static paper catalog from dblp's publication search API."""

import html
import json
import re
import sys
import time
import unicodedata
from http.client import IncompleteRead, RemoteDisconnected
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlparse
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


def fetch_bytes(url, attempts=3, timeout=30):
    request = Request(url, headers={"User-Agent": "SecPaper/1.0 (academic paper index)"})
    for attempt in range(attempts):
        try:
            with urlopen(request, timeout=timeout) as response:
                return response.read()
        except (HTTPError, URLError, TimeoutError, IncompleteRead, RemoteDisconnected) as error:
            if attempt == attempts - 1 or isinstance(error, HTTPError) and error.code not in (429, 500, 502, 503, 504):
                raise
            time.sleep(2 ** attempt)


def fetch_json(url):
    return json.loads(fetch_bytes(url))


def fetch_text(url):
    return fetch_bytes(url, attempts=1, timeout=12).decode("utf-8", "replace")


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


def plain_text(fragment):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def collect_abstracts(papers, cached, get_json=fetch_json):
    abstracts = {paper["id"]: cached[paper["id"]] for paper in papers
                 if isinstance(cached.get(paper["id"]), str) and cached[paper["id"]]}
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


def collect_usenix_abstracts(papers, abstracts, get_text=fetch_text):
    missing = [paper for paper in papers if paper["venue"] == "uss" and paper["id"] not in abstracts]
    for number, year in enumerate(sorted({paper["year"] for paper in missing})):
        if number:
            time.sleep(10)  # USENIX requests a 10-second crawl delay.
        url = f"https://www.usenix.org/conference/usenixsecurity{year % 100:02d}/technical-sessions"
        try:
            page = get_text(url)
        except (HTTPError, URLError, TimeoutError, IncompleteRead, RemoteDisconnected) as error:
            print(f"USENIX abstract page skipped: {error}", file=sys.stderr)
            continue
        by_url = {}
        for article in re.finditer(r'<article\b[^>]*class="[^"]*\bview-mode-schedule\b[^"]*"[^>]*>(.*?)</article>',
                                   page, re.DOTALL):
            block = article.group(1)
            link = re.search(r'<h2[^>]*>\s*<a href="([^"]+)"', block, re.DOTALL)
            description = re.search(r'<div class="[^"]*field-name-field-paper-description-long[^"]*"[^>]*>(.*?)</div>',
                                    block, re.DOTALL)
            if link and description:
                by_url[urljoin("https://www.usenix.org", html.unescape(link.group(1))).rstrip("/")] = plain_text(description.group(1))
        for paper in missing:
            if paper["year"] == year and by_url.get(paper["url"].rstrip("/")):
                abstracts[paper["id"]] = by_url[paper["url"].rstrip("/")]
    return abstracts


def parse_ndss_detail(page):
    match = re.search(r'<div class="paper-data"[^>]*>(.*?)</div>', page, re.DOTALL)
    if match:
        body = match.group(1).split("</strong></p>", 1)
        return plain_text(body[1]) if len(body) == 2 else None
    match = re.search(r'<h2[^>]*>\s*Abstract:\s*</h2>(.*?)(?:</section>|<h2)', page, re.DOTALL | re.IGNORECASE)
    return plain_text(match.group(1)) if match else None


def title_key(title):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", html.unescape(title)).casefold()))


def collect_ndss_abstracts(papers, abstracts, get_json=fetch_json, get_text=fetch_text):
    # shortcut: Length bounds reject obvious metadata fragments; revisit if genuine abstracts fall outside them.
    for paper in papers:
        if paper["venue"] == "ndss" and paper["id"] in abstracts and not 200 <= len(abstracts[paper["id"]]) <= 3000:
            del abstracts[paper["id"]]
    missing = [paper for paper in papers if paper["venue"] == "ndss" and paper["id"] not in abstracts]
    if not missing:
        return abstracts
    by_title = {}
    for paper in missing:
        by_title.setdefault((paper["year"], title_key(paper["title"])), []).append(paper["id"])
    candidates = {}
    first_year = min(paper["year"] for paper in missing)
    last_year = max(paper["year"] for paper in missing)
    for page in range(1, 101):
        url = "https://api.openalex.org/works?" + urlencode({
            "filter": f"locations.source.id:S4306420590,publication_year:{first_year}-{last_year}",
            "page": page, "per_page": 100,
            "select": "display_name,publication_year,abstract_inverted_index"})
        try:
            works = get_json(url)["results"]
        except (HTTPError, URLError, TimeoutError, IncompleteRead, RemoteDisconnected, ValueError, KeyError) as error:
            print(f"NDSS abstract page skipped: {error}", file=sys.stderr)
            break
        for work in works:
            key = (work.get("publication_year"), title_key(work.get("display_name") or ""))
            abstract = decode_abstract(work.get("abstract_inverted_index"))
            if key in by_title and abstract and 200 <= len(abstract) <= 3000:
                candidates.setdefault(key, set()).add(abstract)
        if len(works) < 100:
            break
    for key, values in candidates.items():
        if len(by_title[key]) == len(values) == 1:
            abstracts[by_title[key][0]] = next(iter(values))
    remaining = [paper for paper in missing if paper["id"] not in abstracts
                 and urlparse(paper.get("url", "")).hostname == "www.ndss-symposium.org"]
    if len(remaining) > 100:
        print(f"NDSS detail fallback skipped for {len(remaining)} papers", file=sys.stderr)
        return abstracts
    for paper in remaining:
        time.sleep(1)
        try:
            abstract = parse_ndss_detail(get_text(paper["url"]))
        except (HTTPError, URLError, TimeoutError, IncompleteRead, RemoteDisconnected) as error:
            print(f"NDSS detail skipped: {error}", file=sys.stderr)
            continue
        if abstract and 200 <= len(abstract) <= 3000:
            abstracts[paper["id"]] = abstract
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
    abstracts = collect_usenix_abstracts(catalog["papers"], abstracts)
    abstracts = collect_ndss_abstracts(catalog["papers"], abstracts)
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
