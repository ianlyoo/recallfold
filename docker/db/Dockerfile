# PostgreSQL 17 with PGroonga (Korean/Japanese/Chinese full text) and pgvector (search by meaning).
FROM groonga/pgroonga:4.1.0-debian-17
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-17-pgvector \
 && rm -rf /var/lib/apt/lists/*
