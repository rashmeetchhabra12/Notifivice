FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY app ./app
COPY pyproject.toml ./
RUN pip install --no-cache-dir .

COPY scripts ./scripts
RUN chmod +x /app/scripts/start.sh

EXPOSE 8000
CMD ["/app/scripts/start.sh"]
