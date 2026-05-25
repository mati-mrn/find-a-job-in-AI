import sqlite3
import unittest

from FindAJob import Opportunity, Source, keyword_matches, parse_source, save_opportunities


class FindAJobTests(unittest.TestCase):
    def test_keyword_matches_are_case_insensitive(self):
        matches = keyword_matches("Frontier AI safety policy role", ["policy", "Safety", "biology"])

        self.assertEqual(matches, ("policy", "Safety"))

    def test_parse_source_finds_relevant_link(self):
        source = Source(
            name="Example Lab",
            url="https://example.org/careers/",
            keywords=("policy", "safety"),
            category="frontier-lab",
            priority=5,
        )
        html = """
        <html>
          <body>
            <a href="/careers/model-policy">Model Policy, Frontier Safety</a>
            <a href="/about">About</a>
          </body>
        </html>
        """

        matches = parse_source(source, html)

        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].title, "Model Policy, Frontier Safety")
        self.assertEqual(matches[0].matched_keywords, ("policy", "safety"))

    def test_save_opportunities_deduplicates_seen_items(self):
        conn = sqlite3.connect(":memory:")
        conn.execute(
            """
            CREATE TABLE opportunities (
                id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                category TEXT NOT NULL,
                matched_keywords TEXT NOT NULL,
                score INTEGER NOT NULL,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL
            )
            """
        )
        item = Opportunity(
            source="Example",
            title="AI Policy Fellow",
            url="https://example.org/fellow",
            category="fellowship",
            matched_keywords=("AI", "policy"),
            score=20,
            first_seen="2026-05-25",
        )

        self.assertEqual(len(save_opportunities(conn, [item])), 1)
        self.assertEqual(len(save_opportunities(conn, [item])), 0)


if __name__ == "__main__":
    unittest.main()
