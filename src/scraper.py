"""Scrape support.optisigns.com help articles (Zendesk Help Center API) to clean Markdown."""

from __future__ import annotations

import argparse
import logging
import re
import unicodedata
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from markdownify import markdownify
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger(__name__)

API_URL = "https://support.optisigns.com/api/v2/help_center/en-us/articles.json?per_page=100"
TIMEOUT = 30  # seconds per request

REMOVE_TAGS = ["img", "script", "style", "iframe"]
UNWRAP_TAGS = ["span", "font"]
DROP_ATTRS = ["style", "class", "id"]
# Tags that are meaningful even with no text (line breaks, rules, table structure).
KEEP_EMPTY = {"br", "hr", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "col", "colgroup"}


def _session() -> requests.Session:
    retry = Retry(
        total=3,
        backoff_factor=1,  # 1s, 2s, 4s
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.headers["User-Agent"] = "kb-sync-bot/1.0"
    return session


def _fetch_all(url: str | None = API_URL) -> list[dict]:
    """Return every article from the API, drafts included, following next_page."""
    articles: list[dict] = []
    with _session() as session:
        while url:
            resp = session.get(url, timeout=TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
            articles.extend(data.get("articles", []))
            log.debug("fetched page, total so far %d", len(articles))
            url = data.get("next_page")
    return articles


def fetch_articles() -> list[dict]:
    """Return all published (non-draft) articles."""
    return [a for a in _fetch_all() if not a.get("draft")]


def _clean_html(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup.find_all(REMOVE_TAGS):
        tag.decompose()
    for tag in soup.find_all(UNWRAP_TAGS):
        tag.unwrap()
    for tag in soup.find_all(True):
        for attr in DROP_ATTRS:
            tag.attrs.pop(attr, None)
    # Children come after parents in find_all order, so walking it backwards
    # removes inner empties first and lets their parents become empty too.
    for tag in reversed(soup.find_all(True)):
        if tag.name in KEEP_EMPTY or tag.get_text(strip=True):
            continue
        if tag.find(["hr", "table"]):
            continue
        tag.decompose()
    return str(soup)


def _tidy_markdown(md: str) -> str:
    md = md.replace("\xa0", " ").replace("\u200b", "")
    md = "\n".join(line.rstrip() for line in md.splitlines())
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip()


def article_to_markdown(article: dict) -> str:
    """Deterministic Markdown for one article: title, source URL, body."""
    body = markdownify(
        _clean_html(article.get("body") or ""),
        heading_style="ATX",
        bullets="-",
        code_language="",
        newline_style="BACKSLASH",  # survives trailing-space stripping
    )
    title = (article.get("title") or "").replace("\xa0", " ").strip()
    return f"# {title}\n\nArticle URL: {article['html_url']}\n\n{_tidy_markdown(body)}\n"


def filename_for(article: dict) -> str:
    """'{id}-{slug}.md' with an ASCII, Windows-safe slug of at most 60 chars."""
    ascii_title = unicodedata.normalize("NFKD", article.get("title") or "").encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-")
    slug = slug[:60].rstrip("-") or "article"
    return f"{article['id']}-{slug}.md"


def write_articles(articles: list[dict], out_dir: Path) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    for article in articles:
        path = out_dir / filename_for(article)
        path.write_text(article_to_markdown(article), encoding="utf-8", newline="\n")
    return len(articles)


def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape OptiSigns help articles to Markdown.")
    parser.add_argument("--out", default="out/articles", help="output directory")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    all_articles = _fetch_all()
    published = [a for a in all_articles if not a.get("draft")]
    written = write_articles(published, Path(args.out))
    log.info(
        "fetched=%d written=%d skipped_drafts=%d out=%s",
        len(all_articles), written, len(all_articles) - len(published), args.out,
    )


if __name__ == "__main__":
    main()
