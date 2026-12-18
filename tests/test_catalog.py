import unittest
from http.client import IncompleteRead
from io import BytesIO
from unittest.mock import patch

from scripts.update_catalog import (normalize_hit, build_catalog, decode_abstract, collect_abstracts,
                                    collect_usenix_abstracts, collect_ndss_abstracts, parse_ndss_detail,
                                    fetch_json, fetch_text)


class CatalogTests(unittest.TestCase):
    def test_official_link_and_author_list(self):
        hit = {"info": {"key": "conf/uss/Test26", "title": "A &amp; B.",
                        "year": "2026", "venue": "USENIX Security Symposium",
                        "type": "Conference and Workshop Papers",
                        "authors": {"author": [{"text": "Alice 0001"}, {"text": "Bob"}]},
                        "ee": ["https://doi.org/10.1/test", "https://www.usenix.org/conference/usenixsecurity26/presentation/test"],
                        "url": "https://dblp.org/rec/conf/uss/Test26"}}
        paper = normalize_hit("uss", hit, 2017, 2026)
        self.assertEqual(paper["title"], "A & B")
        self.assertEqual(paper["authors"], ["Alice", "Bob"])
        self.assertEqual(paper["link_type"], "official")
        self.assertIn("usenix.org", paper["url"])

    def test_excludes_workshop_and_non_paper(self):
        base = {"key": "conf/dsn/Test26", "title": "Example", "year": "2026",
                "type": "Conference and Workshop Papers", "url": "https://dblp.org/rec/conf/dsn/Test26"}
        self.assertIsNone(normalize_hit("dsn", {"info": {**base, "venue": "DSN-W"}}, 2017, 2026))
        self.assertIsNone(normalize_hit("dsn", {"info": {**base, "venue": "DSN", "title": "Preface"}}, 2017, 2026))
        self.assertIsNotNone(normalize_hit("dsn", {"info": {**base, "venue": "DSN"}}, 2017, 2026))
        ccs = {**base, "key": "conf/ccs/Intro26", "venue": "CCS",
               "title": "The 20th Workshop on Security"}
        self.assertIsNone(normalize_hit("ccs", {"info": ccs}, 2017, 2026))
        self.assertIsNone(normalize_hit("ccs", {"info": {**ccs, "title": "A Study (Poster)"}}, 2017, 2026))

    def test_fallback_and_window(self):
        hit = {"info": {"key": "conf/ccs/Test17", "title": "Example", "year": "2017",
                        "venue": "CCS", "type": "Conference and Workshop Papers",
                        "doi": "10.1145/123", "url": "https://dblp.org/rec/conf/ccs/Test17"}}
        self.assertEqual(normalize_hit("ccs", hit, 2017, 2026)["url"], "https://doi.org/10.1145/123")
        self.assertIsNone(normalize_hit("ccs", hit, 2018, 2027))

    def test_catalog_deduplicates(self):
        hit = {"info": {"key": "conf/raid/Test26", "title": "Example", "year": "2026",
                        "venue": "RAID", "type": "Conference and Workshop Papers",
                        "url": "https://dblp.org/rec/conf/raid/Test26"}}
        catalog = build_catalog({"raid": [hit, hit]}, 2026)
        self.assertEqual(len(catalog["papers"]), 1)
        self.assertEqual(catalog["years"], [2026, 2025, 2024, 2023, 2022, 2021, 2020, 2019, 2018, 2017])

    def test_abstracts_match_doi_and_keep_cached_values(self):
        papers = [
            {"id": "cached", "url": "https://doi.org/10.1/cached"},
            {"id": "matched", "url": "https://doi.org/10.1/matched"},
            {"id": "missing", "url": "https://doi.org/10.1/missing"},
            {"id": "official", "url": "https://www.usenix.org/example"},
        ]
        calls = []

        def fake_fetch(url):
            calls.append(url)
            return {"results": [
                {"doi": "https://doi.org/10.1/matched", "abstract_inverted_index": {"A": [0], "summary": [1]}},
                {"doi": "https://doi.org/10.1/unrelated", "abstract_inverted_index": {"Wrong": [0]}},
            ]}

        abstracts = collect_abstracts(papers, {"cached": "Saved abstract"}, fake_fetch)
        self.assertEqual(abstracts, {"cached": "Saved abstract", "matched": "A summary"})
        self.assertEqual(len(calls), 1)
        self.assertNotIn("10.1/cached", calls[0])

    def test_invalid_abstract_index_is_ignored(self):
        self.assertIsNone(decode_abstract({"Gap": [1]}))
        self.assertIsNone(decode_abstract({"Duplicate": [0], "Word": [0]}))

    def test_cached_abstract_survives_openalex_failure(self):
        def unavailable(_url):
            raise TimeoutError("unavailable")

        papers = [{"id": "cached", "url": "https://doi.org/10.1/cached"},
                  {"id": "new", "url": "https://doi.org/10.1/new"}]
        self.assertEqual(collect_abstracts(papers, {"cached": "Saved abstract"}, unavailable),
                         {"cached": "Saved abstract"})

    def test_retries_incomplete_http_response(self):
        with patch("scripts.update_catalog.urlopen", side_effect=[IncompleteRead(b"partial"), BytesIO(b'{"ok": true}')]), \
             patch("scripts.update_catalog.time.sleep"):
            self.assertEqual(fetch_json("https://example.org/data"), {"ok": True})

    def test_usenix_schedule_matches_exact_paper_url(self):
        papers = [{"id": "matched", "venue": "uss", "year": 2025,
                   "url": "https://www.usenix.org/conference/usenixsecurity25/presentation/example"},
                  {"id": "missing", "venue": "uss", "year": 2025,
                   "url": "https://www.usenix.org/conference/usenixsecurity25/presentation/other"}]
        page = ('<article class="node-paper view-mode-schedule"><h2><a href="/conference/usenixsecurity25/presentation/example">'
                'Example</a></h2><div class="field-name-field-paper-description-long"><p>A real &amp; useful abstract.</p>'
                '</div></article>')
        with patch("scripts.update_catalog.time.sleep"):
            result = collect_usenix_abstracts(papers, {}, lambda _url: page)
        self.assertEqual(result, {"matched": "A real & useful abstract."})

    def test_ndss_source_matches_title_and_year_only(self):
        papers = [{"id": "matched", "venue": "ndss", "year": 2025, "title": "A Study: On Security"},
                  {"id": "wrong-year", "venue": "ndss", "year": 2024, "title": "Another Paper"}]
        summary = " ".join(["Research"] * 40)

        def source(_url):
            return {"results": [
                {"display_name": "A Study — On Security", "publication_year": 2025,
                 "abstract_inverted_index": {"Research": list(range(40))}},
                {"display_name": "Another Paper", "publication_year": 2023,
                 "abstract_inverted_index": {"Wrong": [0]}},
            ]}

        self.assertEqual(collect_ndss_abstracts(papers, {}, source), {"matched": summary})

    def test_ndss_rejects_short_or_oversized_cached_text(self):
        papers = [{"id": "short", "venue": "ndss", "year": 2025, "title": "Short"},
                  {"id": "long", "venue": "ndss", "year": 2025, "title": "Long"}]
        result = collect_ndss_abstracts(papers, {"short": "heat lamp", "long": "x" * 4000},
                                        lambda _url: {"results": []})
        self.assertEqual(result, {})

    def test_ndss_detail_extractors_exclude_author_text(self):
        ndss_new = ('<div class="paper-data"><p><strong><p>Alice and Bob</p></strong></p>'
                    '<p><p>New research explains the result.</p></p></div>')
        ndss_old = ('<h2 class="wp-block-heading">Abstract:</h2>'
                    '<p class="wp-block-paragraph">Older research &amp; results.</p></section>')
        self.assertEqual(parse_ndss_detail(ndss_new), "New research explains the result.")
        self.assertEqual(parse_ndss_detail(ndss_old), "Older research & results.")
        self.assertIsNone(parse_ndss_detail('<p>Authors only</p>'))

    def test_failed_usenix_schedule_does_not_crawl_every_detail(self):
        calls = []

        def unavailable(url):
            calls.append(url)
            raise TimeoutError("unavailable")

        papers = [{"id": str(i), "venue": "uss", "year": 2026,
                   "url": f"https://www.usenix.org/conference/usenixsecurity26/presentation/{i}"}
                  for i in range(30)]
        with patch("scripts.update_catalog.time.sleep"):
            self.assertEqual(collect_usenix_abstracts(papers, {}, unavailable), {})
        self.assertEqual(len(calls), 1)

    def test_html_fetch_does_not_retry_slow_detail_pages(self):
        with patch("scripts.update_catalog.urlopen", side_effect=TimeoutError("slow")) as fetch, \
             patch("scripts.update_catalog.time.sleep"):
            with self.assertRaises(TimeoutError):
                fetch_text("https://www.ndss-symposium.org/ndss-paper/example/")
        self.assertEqual(fetch.call_count, 1)


if __name__ == "__main__":
    unittest.main()
