FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /opt/dagster/app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY analytics ./analytics
COPY pipeline ./pipeline
COPY jobs ./jobs
COPY scripts ./scripts
COPY app ./app
COPY config ./config
COPY tests ./tests
COPY pytest.ini .

ENV PYTHONPATH=/opt/dagster/app
