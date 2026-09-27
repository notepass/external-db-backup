# Debian 13 (trixie) ships PostgreSQL 17 and MariaDB 11.x clients, matching
# the database host. pg_dump must be at least the major version of the server.
FROM debian:trixie-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        python3 \
        postgresql-client-17 \
        mariadb-client \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY db-backup.py .

ENTRYPOINT ["python3", "db-backup.py"]
