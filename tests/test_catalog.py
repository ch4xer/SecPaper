import unittest

from scripts.update_catalog import normalize_hit, build_catalog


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


if __name__ == "__main__":
    unittest.main()
