#!/bin/sh
# Runs once, on first start of an empty data volume.
# Creates the test database and enables extensions in both databases.
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    CREATE DATABASE jarvis_test OWNER "$POSTGRES_USER";
EOSQL
for db in "$POSTGRES_DB" jarvis_test; do
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$db" <<-EOSQL
    CREATE EXTENSION IF NOT EXISTS vector;
    CREATE EXTENSION IF NOT EXISTS pg_trgm;
EOSQL
done
