FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    PIP_NO_CACHE_DIR=1 \
    HOST=0.0.0.0 \
    PORT=7870

WORKDIR /srv

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app/ app/
RUN mkdir -p data

# SQLite demo CRM + call history live here: mount a volume on /srv/data to keep them across deploys.
VOLUME ["/srv/data"]
EXPOSE 7870

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:7870/healthz', timeout=4).status == 200 else 1)"

WORKDIR /srv/app
CMD ["python", "server.py"]
