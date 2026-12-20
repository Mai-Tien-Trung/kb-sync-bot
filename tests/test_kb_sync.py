"""Offline tests: no OpenAI key, no Zendesk calls."""

import re

from src.report import render_markdown
from src.scraper import article_to_markdown, filename_for
from src.sync import Doc, classify
from src.vector_store import content_hash, estimate_chunks

ARTICLE = {
    "id": 360051014713,
    "title": "How to Use YouTube with OptiSigns",
    "html_url": "https://support.optisigns.com/hc/en-us/articles/360051014713",
    "body": (
        '<h2 style="color:red">Step 1</h2>'
        '<p><span style="font-size:14px">Open the <a href="https://app.optisigns.com">app</a>.</span></p>'
        '<img src="https://example.com/shot.png">'
        "<pre><code>print('hello')</code></pre>"
    ),
}


def test_article_to_markdown_keeps_structure_and_drops_noise():
    md = article_to_markdown(ARTICLE)
    assert md.startswith("# How to Use YouTube with OptiSigns\n")
    assert f"Article URL: {ARTICLE['html_url']}" in md
    assert "## Step 1" in md
    assert "[app](https://app.optisigns.com)" in md
    assert "```" in md and "print('hello')" in md
    assert "shot.png" not in md  # images dropped
    assert "style" not in md and "<span" not in md  # inline styles gone


def test_filename_for_is_windows_safe():
    name = filename_for({"id": 42, "title": 'Café: "Setup" <guide> / v2? *new* | é' + "x" * 100})
    assert name.startswith("42-") and name.endswith(".md")
    assert not re.search(r'[<>:"/\\|?*\s]', name)
    assert name.isascii()
    assert len(name) <= len("42-") + 60 + len(".md")


def test_filename_for_empty_title_has_fallback():
    assert filename_for({"id": 7, "title": "???"}) == "7-article.md"


def test_content_hash_is_stable_and_sensitive():
    assert content_hash("same text") == content_hash("same text")
    assert content_hash("same text") != content_hash("same text!")


def _doc(article_id: str, text: str) -> Doc:
    return Doc(article_id, f"Title {article_id}", f"{article_id}.md", text, content_hash(text))


def test_classify_splits_added_updated_skipped():
    docs = [_doc("1", "unchanged"), _doc("2", "edited body"), _doc("3", "brand new")]
    store_state = {
        "1": {"file_id": "file-a", "content_hash": content_hash("unchanged")},
        "2": {"file_id": "file-b", "content_hash": content_hash("old body")},
        "9": {"file_id": "file-z", "content_hash": "whatever"},  # removed upstream: ignored
    }
    plan = classify(docs, store_state)
    assert [d.article_id for d in plan.added] == ["3"]
    assert [d.article_id for d in plan.updated] == ["2"]
    assert [d.article_id for d in plan.skipped] == ["1"]


def test_estimate_chunks_grows_with_length():
    assert estimate_chunks("A short article.") == 1
    long_text = "OptiSigns digital signage player setup guide. " * 1000
    assert estimate_chunks(long_text) > 5
    assert estimate_chunks(long_text * 2) > estimate_chunks(long_text)


def test_render_markdown_shows_counts_and_titles():
    summary = {
        "status": "ok", "finished_at": "2026-12-20T02:00:05+00:00", "fetched": 399,
        "added": 1, "updated": 0, "skipped": 398, "failed": 0,
        "estimated_chunks_uploaded": 3, "added_titles": ["New article"], "updated_titles": [],
    }
    md = render_markdown(summary, ["a log line"])
    assert "| Added | 1 |" in md
    assert "09:00 Vietnam" in md  # 02:00 UTC
    assert "- New article" in md
    assert "a log line" in md
