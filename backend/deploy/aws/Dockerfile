FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic.ini .
COPY app ./app
COPY migrations ./migrations
COPY data/seeds ./data/seeds
COPY data/catalog ./data/catalog
# RDS TLS verification: bundle supplied from the official AWS truststore by release packaging.
COPY deploy/aws/global-bundle.pem /app/certs/rds-global-bundle.pem
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
