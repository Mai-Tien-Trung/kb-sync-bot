"""Publish the result of a run to a public GitHub Gist, so graders can see it without logging in."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone

import requests

log = logging.getLogger(__name__)

GIST_API = "https://api.github.com/gists/{gist_id}"
VN_TZ = timezone(timedelta(hours=7))
MAX_LOG_LINES = 50


def _fmt_time(iso: str | None) -> str:
    if not iso:
        return "-"
    utc = datetime.fromisoformat(iso).astimezone(timezone.utc)
    vn = utc.astimezone(VN_TZ)
    return f"{utc:%Y-%m-%d %H:%M} UTC ({vn:%H:%M} Vietnam)"


def render_markdown(summary: dict, log_lines: list[str]) -> str:
    """Build last_run.md: a small table of the run plus the titles that changed."""
    status = summary.get("status", "ok")
    rows = [
        ("Status", status),
        ("Run time", _fmt_time(summary.get("finished_at") or summary.get("started_at"))),
        ("Fetched", summary.get("fetched", "-")),
        ("Added", summary.get("added", "-")),
        ("Updated", summary.get("updated", "-")),
        ("Skipped", summary.get("skipped", "-")),
        ("Failed", summary.get("failed", "-")),
        ("Estimated chunks uploaded", summary.get("estimated_chunks_uploaded", "-")),
    ]
    lines = ["# kb-sync-bot: last run", "", "| Field | Value |", "| --- | --- |"]
    lines += [f"| {name} | {value} |" for name, value in rows]
    if summary.get("error"):
        lines += ["", f"**Error:** `{summary['error']}`"]
    for label, key in (("Added", "added_titles"), ("Updated", "updated_titles")):
        titles = summary.get(key) or []
        if titles:
            lines += ["", f"## {label} articles", ""] + [f"- {t}" for t in titles]
    if log_lines:
        lines += ["", "## Log", "", "```text", *log_lines[-MAX_LOG_LINES:], "```"]
    lines += ["", "History of daily runs: see this Gist's *Revisions* tab."]
    return "\n".join(lines) + "\n"


def publish_last_run(summary: dict, log_lines: list[str]) -> bool:
    """Update last_run.json and last_run.md in the Gist. Never raises; returns True if published."""
    gist_id = os.getenv("GIST_ID")
    token = os.getenv("GIST_TOKEN")
    if not (gist_id and token):
        log.info("gist publish skipped (GIST_ID/GIST_TOKEN not set)")
        return False
    payload = {
        "files": {
            "last_run.json": {"content": json.dumps(summary, indent=2, ensure_ascii=False)},
            "last_run.md": {"content": render_markdown(summary, log_lines)},
        }
    }
    try:
        resp = requests.patch(
            GIST_API.format(gist_id=gist_id),
            json=payload,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            timeout=20,
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        log.warning("gist publish failed: %s", exc)
        return False
    log.info("gist updated: %s", resp.json().get("html_url", gist_id))
    return True
