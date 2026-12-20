# Daily sync job: scrape the help center, upload new/changed articles, exit.
FROM python:3.11-slim

# No .pyc files, and logs appear immediately (no output buffering)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies first so this layer is cached when only code changes
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY main.py .

# Run as a non-root user; it must own /app/out (articles + last_run.json)
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /app/out \
    && chown -R app:app /app/out
USER app

# Both `docker run <image>` and `docker run <image> main.py` run `python main.py`
ENTRYPOINT ["python"]
CMD ["main.py"]
