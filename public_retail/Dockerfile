FROM python:3.13-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY public_retail/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY public_retail ./public_retail

USER 65534:65534
CMD ["python", "-m", "public_retail.server", "--host", "0.0.0.0", "--db", "/data/retail.sqlite3"]
