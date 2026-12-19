"""Daily delta sync: scrape, compare hashes with the vector store, upload only what changed.

The vector store is the state. Each file carries attributes {article_id, content_hash},
so the job needs no database or persistent disk and can run on an ephemeral machine.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from src.scraper import article_to_markdown, fetch_articles, filename_for
from src.vector_store import (
    MAX_WORKERS,
    content_hash,
    delete_store_file,
    estimate_chunks,
    get_or_create_store,
    list_store_files,
    upload_markdown,
)

log = logging.getLogger(__name__)

OUT_DIR = Path("out")
ARTICLES_DIR = OUT_DIR / "articles"
LAST_RUN = OUT_DIR / "last_run.json"


@dataclass
class Doc:
    article_id: str
    title: str
    filename: str
    markdown: str
    content_hash: str


@dataclass
class Plan:
    added: list[Doc] = field(default_factory=list)
    updated: list[Doc] = field(default_factory=list)
    skipped: list[Doc] = field(default_factory=list)


def build_docs(articles: list[dict]) -> list[Doc]:
    docs = []
    for a in articles:
        md = article_to_markdown(a)
        docs.append(Doc(str(a["id"]), a.get("title", ""), filename_for(a), md, content_hash(md)))
    return docs


def classify(docs: list[Doc], store_state: dict[str, dict[str, str]]) -> Plan:
    """Pure function: added = not in store, updated = hash differs, skipped = hash equal."""
    plan = Plan()
    for doc in docs:
        current = store_state.get(doc.article_id)
        if current is None:
            plan.added.append(doc)
        elif current.get("content_hash") != doc.content_hash:
            plan.updated.append(doc)
        else:
            plan.skipped.append(doc)
    return plan


def _upload(store_id: str, doc: Doc, old_file_id: str | None) -> bool:
    """Upload one doc; for an update, delete the old file only after the new one is completed."""
    path = ARTICLES_DIR / doc.filename
    path.write_text(doc.markdown, encoding="utf-8", newline="\n")
    try:
        if upload_markdown(store_id, path, doc.article_id, doc.content_hash) != "completed":
            return False
    except Exception as exc:
        log.warning("upload failed for %s: %s", doc.filename, exc)
        return False
    if old_file_id:
        try:
            delete_store_file(store_id, old_file_id)
        except Exception as exc:  # new copy is live; a leftover old copy is not fatal
            log.warning("could not delete old file %s for %s: %s", old_file_id, doc.filename, exc)
    return True


def sync() -> dict:
    """Run one sync and return the summary (also written to out/last_run.json)."""
    started = datetime.now(timezone.utc)
    store_id = get_or_create_store()
    docs = build_docs(fetch_articles())
    state = list_store_files(store_id)
    plan = classify(docs, state)
    log.info("fetched=%d in_store=%d to_add=%d to_update=%d",
             len(docs), len(state), len(plan.added), len(plan.updated))

    ARTICLES_DIR.mkdir(parents=True, exist_ok=True)
    jobs = [(d, None) for d in plan.added] + [(d, state[d.article_id]["file_id"]) for d in plan.updated]
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        results = list(pool.map(lambda job: _upload(store_id, *job), jobs))

    ok = {d.article_id for (d, _), success in zip(jobs, results) if success}
    added = [d for d in plan.added if d.article_id in ok]
    updated = [d for d in plan.updated if d.article_id in ok]
    summary = {
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "store_id": store_id,
        "fetched": len(docs),
        "added": len(added),
        "updated": len(updated),
        "skipped": len(plan.skipped),
        "failed": len(jobs) - len(ok),
        "estimated_chunks_uploaded": sum(estimate_chunks(d.markdown) for d in added + updated),
        "added_titles": [d.title for d in added],
        "updated_titles": [d.title for d in updated],
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    LAST_RUN.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"added={summary['added']} updated={summary['updated']} "
          f"skipped={summary['skipped']} failed={summary['failed']}", flush=True)
    return summary
