"""Entry point for the daily job: sync the help center into the vector store, publish the result, exit."""

import logging
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv


class ListHandler(logging.Handler):
    """Keeps formatted log lines in memory so they can be attached to the Gist report."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


def main() -> int:
    load_dotenv()  # local runs only; in Docker/Railway the env vars are set directly
    fmt = "%(asctime)s %(levelname)s %(message)s"
    logging.basicConfig(level=logging.INFO, format=fmt)
    for noisy in ("httpx", "httpx2", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    captured = ListHandler()
    captured.setFormatter(logging.Formatter(fmt))
    logging.getLogger().addHandler(captured)

    from src.report import publish_last_run
    from src.sync import sync  # after load_dotenv so the client sees the key

    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        summary = sync()
        summary["status"] = "ok" if not summary["failed"] else "partial failure"
        exit_code = 1 if summary["failed"] else 0
    except Exception as exc:
        logging.exception("sync failed (API unreachable or misconfigured)")
        summary = {"status": "failed", "started_at": started, "error": f"{type(exc).__name__}: {exc}"}
        print("status=failed", flush=True)
        exit_code = 1

    publish_last_run(summary, captured.lines)  # a failed publish never changes the exit code
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
