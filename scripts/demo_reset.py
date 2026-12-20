"""Demo helper: make the next sync show a visible delta.

Deletes N random files from the vector store (next run: added=N) and marks M others
with content_hash="stale" (next run: updated=M). Running main.py afterwards restores
everything, so the store ends up complete again.

    python -m scripts.demo_reset                 # dry run: only shows what it would do
    python -m scripts.demo_reset --yes           # do it (default: forget 2, stale 1)
    python -m scripts.demo_reset --forget 3 --stale 2 --yes

For demos only; the daily job never uses it.
"""

from __future__ import annotations

import argparse
import os
import random

from dotenv import load_dotenv


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--forget", type=int, default=2, help="files to delete from the store")
    parser.add_argument("--stale", type=int, default=1, help="files whose content_hash is set to 'stale'")
    parser.add_argument("--yes", action="store_true", help="actually change the store (otherwise dry run)")
    args = parser.parse_args()

    load_dotenv()
    from src.vector_store import delete_store_file, get_client, list_store_files

    store_id = os.getenv("VECTOR_STORE_ID")
    if not store_id:
        raise SystemExit("Set VECTOR_STORE_ID in .env")

    state = list_store_files(store_id)
    picked = random.sample(sorted(state), args.forget + args.stale)
    forget, stale = picked[: args.forget], picked[args.forget :]
    print(f"store has {len(state)} files; forget {forget}, mark stale {stale}")
    if not args.yes:
        print("dry run: nothing changed. Add --yes to apply.")
        return

    for article_id in forget:
        delete_store_file(store_id, state[article_id]["file_id"])
        print(f"deleted article {article_id}")
    client = get_client()
    for article_id in stale:
        client.vector_stores.files.update(
            state[article_id]["file_id"],
            vector_store_id=store_id,
            attributes={"article_id": article_id, "content_hash": "stale"},
        )
        print(f"marked article {article_id} stale")
    print(f"done. Next sync should print added={len(forget)} updated={len(stale)}")


if __name__ == "__main__":
    main()
