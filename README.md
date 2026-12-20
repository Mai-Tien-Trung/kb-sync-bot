# kb-sync-bot

**What it does.** Scrapes every support.optisigns.com help article (~399) via the public Zendesk API into clean Markdown, uploads them to an OpenAI vector store, and runs daily as a Docker job that uploads only new or changed articles.

## Setup
Python 3.11+. Copy `.env.sample` to `.env` and fill `OPENAI_API_KEY` (or `API_KEY`) and `VECTOR_STORE_ID`. `GIST_ID`/`GIST_TOKEN` (token with only the `gist` scope) are optional locally.

## Run locally (PowerShell)
```powershell
python -m venv .venv; .venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m src.scraper        # out/articles/*.md
.venv\Scripts\python -m src.vector_store   # first upload only: creates the store, prints its id and chunk estimate
.venv\Scripts\python main.py               # daily delta sync
.venv\Scripts\pytest                       # offline tests (also run by GitHub Actions)

docker build -t kb-sync-bot .
docker run --rm -e API_KEY=sk-... kb-sync-bot main.py; echo $LASTEXITCODE   # runs once, exits 0
```
Without `VECTOR_STORE_ID` the job reuses the store named `optibot-kb`, or creates it and uploads everything on a fresh account.

## Daily job
Railway cron service built from this repo's `Dockerfile`, schedule `0 2 * * *` (UTC = 09:00 Vietnam), restart policy *Never*. After every run the job updates a public Gist: **[run log](https://gist.github.com/Mai-Tien-Trung/1d25083eb2d9fb92404e6fd84385e754)**; its *Revisions* tab is the run history. Sample log: `added=0 updated=0 skipped=399 failed=0`. Exit code is 1 if any upload fails. Runs on Railway's 30-day trial (started 20 Dec 2026), after which the schedule stops.

**Delta detection.** Each store file carries `attributes {article_id, content_hash}` (SHA-256 of the Markdown). A run lists the store, then adds unknown articles, re-uploads articles whose hash changed (old file deleted only after the new one is indexed), and skips the rest. The store is the state, so the container needs no disk or database. For demos, `python -m scripts.demo_reset --yes` deletes 2 store files and marks 1 stale, so the next run prints `added=2 updated=1` and restores the store.

## Chunking strategy
Static, 800 tokens with 200 overlap. Help articles are short step-by-step guides: 800 tokens keeps a whole procedure in one chunk, and the overlap keeps a step that falls on a boundary intact in both neighbours. The API does not return chunk counts, so the log shows an estimate computed with `tiktoken` under the same rule (973 chunks for the full set).

## Assistant
The Assistants API was retired in Aug 2026, so the assistant is a saved prompt in the OpenAI Playground (Responses) with model `gpt-6-luna` and the `file_search` tool attached to the vector store. System prompt, verbatim:
```
You are OptiBot, the customer-support bot for OptiSigns.com.
• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply.
```

## Screenshot
![Playground answer to "How do I add a YouTube video?"](docs/screenshot.png)

## What I cut / next steps
- Articles removed from the site are not deleted from the store (would add a "deleted" set to `classify`).
- Images and iframes are dropped; only text, links, tables and code are kept.
- Chunk count is an estimate; the Article URL appears only in a long article's first chunk (could prefix every chunk).
- Next: alert on failure (e.g. a GitHub issue), and evaluate answers on a small question set.
