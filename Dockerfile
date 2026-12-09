FROM python:3.12-slim

ARG SERVICE
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Install the shared dependencies; the same versions are used for local development.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Each image contains only its own service code.
RUN test "$SERVICE" = catalog || test "$SERVICE" = order || test "$SERVICE" = frontend
COPY ${SERVICE}/ /app/${SERVICE}/
ENV SERVICE_MODULE=${SERVICE}

# The database directories are writable by a non-root process.
RUN groupadd --gid 10001 bookstore \
    && useradd --uid 10001 --gid bookstore --no-create-home bookstore \
    && mkdir -p /data \
    && chown bookstore:bookstore /data
USER bookstore

CMD ["sh", "-c", "exec python -m \"$SERVICE_MODULE\""]
