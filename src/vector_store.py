"""Upload Markdown articles to an OpenAI vector store and manage its files.

Chunking strategy: static, 800-token chunks with 200 tokens of overlap.
Help articles are short and step-based; 800 tokens keeps a whole section of
instructions together, and the 200-token overlap stops a step that falls on a
chunk boundary from being cut in half. OpenAI does not report chunk counts, so
estimate_chunks() applies the same rule to a tiktoken count.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import lru_cache
from pathlib import Path

import tiktoken
from dotenv import load_dotenv
from openai import OpenAI

log = logging.getLogger(__name__)

STORE_NAME = "optibot-kb"
MAX_CHUNK_TOKENS = 800
CHUNK_OVERLAP_TOKENS = 200
CHUNKING_STRATEGY = {
    "type": "static",
    "static": {
        "max_chunk_size_tokens": MAX_CHUNK_TOKENS,
        "chunk_overlap_tokens": CHUNK_OVERLAP_TOKENS,
    },
}
MAX_WORKERS = 8
POLL_SECONDS = 1.0
POLL_TIMEOUT = 300.0


@lru_cache(maxsize=1)
def get_client() -> OpenAI:
    api_key = os.getenv("OPENAI_API_KEY") or os.getenv("API_KEY")
    if not api_key:
        raise RuntimeError("Set OPENAI_API_KEY (or API_KEY) in the environment or .env")
    return OpenAI(api_key=api_key)


def get_or_create_store() -> str:
    """Return VECTOR_STORE_ID from env; else reuse the store named STORE_NAME; else create it.

    Reusing by name means a run without VECTOR_STORE_ID never creates a duplicate store,
    while `docker run -e API_KEY=...` on a fresh account still works (creates + uploads all).
    """
    store_id = os.getenv("VECTOR_STORE_ID")
    if store_id:
        get_client().vector_stores.retrieve(store_id)  # fail fast on a wrong id
        return store_id
    existing = [s for s in get_client().vector_stores.list(limit=100) if s.name == STORE_NAME]
    if existing:
        store = max(existing, key=lambda s: s.file_counts.completed)
        log.warning("VECTOR_STORE_ID not set; reusing store %r (%s)", STORE_NAME, store.id)
        return store.id
    store = get_client().vector_stores.create(name=STORE_NAME)
    print(f"Created vector store {store.id}. Put VECTOR_STORE_ID={store.id} in .env")
    return store.id


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def article_id_from_path(path: Path) -> str:
    """Files are named '{id}-{slug}.md'."""
    return path.name.split("-", 1)[0]


def upload_markdown(store_id: str, path: Path, article_id: str, content_hash: str) -> str:
    """Upload one file, attach it to the store and wait. Returns the final status."""
    client = get_client()
    file = client.files.create(file=(path.name, path.read_bytes()), purpose="assistants")
    client.vector_stores.files.create(
        vector_store_id=store_id,
        file_id=file.id,
        attributes={"article_id": article_id, "content_hash": content_hash},
        chunking_strategy=CHUNKING_STRATEGY,
    )
    deadline = time.monotonic() + POLL_TIMEOUT
    while True:
        status = client.vector_stores.files.retrieve(file.id, vector_store_id=store_id).status
        if status in ("completed", "failed", "cancelled"):
            break
        if time.monotonic() > deadline:
            status = "timeout"
            break
        time.sleep(POLL_SECONDS)
    if status != "completed":
        log.warning("%s: %s", path.name, status)
        try:  # do not leave a half-indexed copy in the store
            delete_store_file(store_id, file.id)
        except Exception as exc:
            log.warning("cleanup of %s failed: %s", file.id, exc)
    return status


def list_store_files(store_id: str) -> dict[str, dict[str, str]]:
    """Map article_id -> {"file_id", "content_hash"} for every file in the store."""
    result: dict[str, dict[str, str]] = {}
    for f in get_client().vector_stores.files.list(vector_store_id=store_id, limit=100):
        attrs = f.attributes or {}
        article_id = attrs.get("article_id")
        if article_id:
            result[str(article_id)] = {"file_id": f.id, "content_hash": str(attrs.get("content_hash", ""))}
    return result


def delete_store_file(store_id: str, file_id: str) -> None:
    """Detach the file from the store and delete the underlying file object."""
    client = get_client()
    client.vector_stores.files.delete(file_id, vector_store_id=store_id)
    client.files.delete(file_id)


@lru_cache(maxsize=1)
def _encoding() -> tiktoken.Encoding:
    return tiktoken.get_encoding("o200k_base")


def estimate_chunks(text: str) -> int:
    """Estimated chunk count under the static 800/200 strategy."""
    tokens = len(_encoding().encode(text))
    if tokens <= MAX_CHUNK_TOKENS:
        return 1
    return 1 + math.ceil((tokens - MAX_CHUNK_TOKENS) / (MAX_CHUNK_TOKENS - CHUNK_OVERLAP_TOKENS))


def upload_dir(store_id: str, directory: Path) -> tuple[int, int, int]:
    """Upload every .md file concurrently. Returns (uploaded, failed, estimated_chunks)."""
    paths = sorted(directory.glob("*.md"))
    uploaded = failed = chunks = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {}
        for path in paths:
            text = path.read_text(encoding="utf-8")
            fut = pool.submit(upload_markdown, store_id, path, article_id_from_path(path), content_hash(text))
            futures[fut] = estimate_chunks(text)
        for i, fut in enumerate(as_completed(futures), 1):
            try:
                ok = fut.result() == "completed"
            except Exception as exc:  # one bad file must not stop the batch
                log.warning("upload error: %s", exc)
                ok = False
            if ok:
                uploaded += 1
                chunks += futures[fut]
            else:
                failed += 1
            if i % 50 == 0 or i == len(paths):
                log.info("progress %d/%d", i, len(paths))
    return uploaded, failed, chunks


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload Markdown files to the OpenAI vector store.")
    parser.add_argument("--dir", default="out/articles", help="directory of .md files")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for noisy in ("httpx", "httpx2"):  # openai SDK 3.x logs every request via httpx2
        logging.getLogger(noisy).setLevel(logging.WARNING)
    load_dotenv()

    store_id = get_or_create_store()
    uploaded, failed, chunks = upload_dir(store_id, Path(args.dir))
    counts = get_client().vector_stores.retrieve(store_id).file_counts
    log.info(
        "store=%s uploaded=%d failed=%d estimated_chunks=%d (estimate, %d/%d static)",
        store_id, uploaded, failed, chunks, MAX_CHUNK_TOKENS, CHUNK_OVERLAP_TOKENS,
    )
    log.info(
        "file_counts: completed=%d in_progress=%d failed=%d cancelled=%d total=%d",
        counts.completed, counts.in_progress, counts.failed, counts.cancelled, counts.total,
    )


if __name__ == "__main__":
    main()
