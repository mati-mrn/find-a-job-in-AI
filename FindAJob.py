from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
from urllib.parse import urljoin

import requests
import yaml
from bs4 import BeautifulSoup
from urllib3.exceptions import InsecureRequestWarning


ROOT = Path(__file__).resolve().parent
DEFAULT_SOURCES = ROOT / "sources.yaml"
DEFAULT_DB = ROOT / "seen_jobs.sqlite"
DEFAULT_REPORT_DIR = ROOT / "reports"

TITLE_SELECTORS = (
    "h1",
    "h2",
    "h3",
    "[class*='title']",
    "[class*='job']",
    "[class*='role']",
)

GENERIC_TITLES = {
    "about",
    "careers",
    "contact",
    "events",
    "home",
    "join our team",
    "news",
    "overview",
    "people",
    "privacy policy",
    "programs",
    "research",
    "resources",
    "search",
}

RELEVANT_PATH_TERMS = (
    "ai",
    "career",
    "fellow",
    "governance",
    "job",
    "opportun",
    "policy",
    "role",
    "safety",
    "technology",
)


@dataclass(frozen=True)
class Source:
    name: str
    url: str
    keywords: tuple[str, ...]
    category: str = "jobs"
    priority: int = 1


@dataclass(frozen=True)
class Opportunity:
    source: str
    title: str
    url: str
    category: str
    matched_keywords: tuple[str, ...]
    score: int
    first_seen: str

    @property
    def key(self) -> str:
        raw = f"{self.source}|{self.title}|{self.url}".lower()
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def load_sources(path: Path) -> list[Source]:
    with path.open("r", encoding="utf-8") as file:
        data = yaml.safe_load(file) or {}

    sources = []
    for item in data.get("sources", []):
        sources.append(
            Source(
                name=item["name"],
                url=item["url"],
                keywords=tuple(item.get("keywords", [])),
                category=item.get("category", "jobs"),
                priority=int(item.get("priority", 1)),
            )
        )
    return sources


def init_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS opportunities (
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
    return conn


def fetch_html(url: str, timeout: int = 25, verify_ssl: bool = True) -> str:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (compatible; AI-Policy-Job-Watcher/1.0; "
            "+https://github.com/local/ai-policy-job-watcher)"
        )
    }
    response = requests.get(url, headers=headers, timeout=timeout, verify=verify_ssl)
    response.raise_for_status()
    return response.text


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def keyword_matches(text: str, keywords: Iterable[str]) -> tuple[str, ...]:
    lowered = text.lower()
    return tuple(keyword for keyword in keywords if keyword.lower() in lowered)


def score_match(title: str, text: str, source: Source, matches: tuple[str, ...]) -> int:
    title_lower = title.lower()
    text_lower = text.lower()
    score = len(matches) * 2 + source.priority

    for term in ("policy", "governance", "safety", "risk", "fellowship", "ai"):
        if term in title_lower:
            score += 5
        elif term in text_lower:
            score += 2

    for location in ("san francisco", "berkeley", "stanford", "santa monica", "remote", "washington"):
        if location in text_lower:
            score += 2

    if "engineer" in title_lower and not any(term in title_lower for term in ("policy", "safety", "governance")):
        score -= 3

    return score


def candidate_blocks(soup: BeautifulSoup) -> Iterable[tuple[str, str, str, str]]:
    seen_links: set[str] = set()

    for anchor in soup.find_all("a", href=True):
        href = anchor.get("href", "")
        text = normalize_space(anchor.get_text(" ", strip=True))
        if not text or len(text) < 4:
            continue
        if href in seen_links:
            continue
        seen_links.add(href)

        container = anchor.find_parent(["article", "li", "tr", "section", "div"]) or anchor
        block_text = normalize_space(container.get_text(" ", strip=True))
        title = infer_title(anchor, container, text)
        if not is_useful_candidate(title, href, text):
            continue
        yield title, href, text, block_text


def is_useful_candidate(title: str, href: str, text: str) -> bool:
    href_lower = href.lower()
    title_lower = title.lower()
    text_lower = text.lower()

    if href_lower.startswith(("#", "mailto:", "tel:", "javascript:")):
        return False
    if any(part in href_lower for part in ("cdn-cgi", "linkedin.com", "twitter.com", "facebook.com")):
        return False
    if title_lower in GENERIC_TITLES and not any(term in href_lower for term in RELEVANT_PATH_TERMS):
        return False

    signal_text = f"{title_lower} {text_lower} {href_lower}"
    return any(term in signal_text for term in RELEVANT_PATH_TERMS)


def infer_title(anchor, container, fallback: str) -> str:
    for selector in TITLE_SELECTORS:
        title_node = container.select_one(selector)
        if title_node:
            title = normalize_space(title_node.get_text(" ", strip=True))
            if 4 <= len(title) <= 140:
                return title
    return fallback[:140]


def parse_source(source: Source, html: str) -> list[Opportunity]:
    soup = BeautifulSoup(html, "html.parser")
    today = datetime.now(timezone.utc).date().isoformat()
    opportunities: dict[str, Opportunity] = {}

    for title, href, link_text, block_text in candidate_blocks(soup):
        full_url = urljoin(source.url, href)
        combined = f"{title} {link_text} {full_url}"
        matches = keyword_matches(combined, source.keywords)
        if not matches:
            continue

        score = score_match(title, block_text, source, matches)
        opportunity = Opportunity(
            source=source.name,
            title=title,
            url=full_url,
            category=source.category,
            matched_keywords=matches,
            score=score,
            first_seen=today,
        )
        opportunities[opportunity.key] = opportunity

    return sorted(opportunities.values(), key=lambda item: item.score, reverse=True)


def save_opportunities(conn: sqlite3.Connection, opportunities: Iterable[Opportunity]) -> list[Opportunity]:
    new_items = []
    today = datetime.now(timezone.utc).date().isoformat()

    for item in opportunities:
        existing = conn.execute("SELECT id FROM opportunities WHERE id = ?", (item.key,)).fetchone()
        if existing:
            conn.execute("UPDATE opportunities SET last_seen = ? WHERE id = ?", (today, item.key))
            continue

        conn.execute(
            """
            INSERT INTO opportunities (
                id, source, title, url, category, matched_keywords, score, first_seen, last_seen
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item.key,
                item.source,
                item.title,
                item.url,
                item.category,
                json.dumps(item.matched_keywords),
                item.score,
                item.first_seen,
                today,
            ),
        )
        new_items.append(item)

    conn.commit()
    return sorted(new_items, key=lambda item: item.score, reverse=True)


def write_report(items: list[Opportunity], report_dir: Path) -> Path:
    report_dir.mkdir(exist_ok=True)
    today = datetime.now(timezone.utc).date().isoformat()
    report_path = report_dir / f"{today}.md"

    lines = [f"# AI Policy Opportunities - {today}", ""]
    if not items:
        lines.append("No new matching opportunities found.")
    else:
        lines.append("## New Matches")
        lines.append("")
        for item in items:
            lines.extend(
                [
                    f"### {item.source} - {item.title}",
                    f"- Score: {item.score}",
                    f"- Category: {item.category}",
                    f"- Matched: {', '.join(item.matched_keywords)}",
                    f"- URL: {item.url}",
                    "",
                ]
            )

    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def run(args: argparse.Namespace) -> int:
    if not args.verify_ssl:
        requests.packages.urllib3.disable_warnings(category=InsecureRequestWarning)

    sources = load_sources(args.sources)
    conn = init_db(args.db)
    all_matches: list[Opportunity] = []

    for source in sources:
        try:
            html = fetch_html(source.url, timeout=args.timeout, verify_ssl=args.verify_ssl)
            matches = parse_source(source, html)
            all_matches.extend(matches)
            print(f"{source.name}: {len(matches)} matching links")
        except requests.RequestException as exc:
            print(f"{source.name}: fetch failed ({exc})")

    new_items = save_opportunities(conn, all_matches)
    report_path = write_report(new_items, args.report_dir)

    print()
    print(f"New opportunities: {len(new_items)}")
    print(f"Report: {report_path}")

    for item in new_items[: args.limit]:
        print(f"- [{item.score}] {item.source}: {item.title}")
        print(f"  {item.url}")

    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Watch AI policy and safety job/fellowship sources.")
    parser.add_argument("--sources", type=Path, default=DEFAULT_SOURCES)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR)
    parser.add_argument("--timeout", type=int, default=25)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument(
        "--no-verify-ssl",
        action="store_false",
        dest="verify_ssl",
        help="Disable HTTPS certificate verification for local networks with custom certificates.",
    )
    parser.set_defaults(verify_ssl=True)
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(run(parse_args()))
