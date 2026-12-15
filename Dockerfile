# The bot is one Python process with no build step.
# The database is built at image build time from the CSVs, so a cold start is instant.
FROM python:3.12-slim

WORKDIR /app
COPY . /app

# requests is only needed by the Telegram adapter; the web chat uses the stdlib.
RUN pip install --no-cache-dir requests==2.34.2 \
 && python3 src/ingest.py \
 && python3 tests/test_reconcile.py >/dev/null

ENV PORT=8000
EXPOSE 8000
CMD ["python3", "src/web.py"]
