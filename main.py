"""Entry point for the daily job: sync the help center into the vector store, then exit."""

import logging
import sys

from dotenv import load_dotenv


def main() -> int:
    load_dotenv()  # local runs only; in Docker/Railway the env vars are set directly
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for noisy in ("httpx", "httpx2"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    from src.sync import sync  # after load_dotenv so the client sees the key

    try:
        summary = sync()
    except Exception:
        logging.exception("sync failed (API unreachable or misconfigured)")
        return 1
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
