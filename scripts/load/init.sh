#!/bin/sh
set -eu
test "$POSTGRES_DB" = hobbytree_load464
test "$POSTGRES_USER" = load_owner
for migration in $(ls /migrations/V*.sql | sort -V); do
  psql -X -v ON_ERROR_STOP=1 --single-transaction -U load_owner -d hobbytree_load464 -f "$migration"
done
psql -X -v ON_ERROR_STOP=1 --single-transaction -U load_owner -d hobbytree_load464 -f /fixture/seed.sql
psql -X -v ON_ERROR_STOP=1 -U load_owner -d hobbytree_load464 <<'SQL'
CREATE ROLE load_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD 'TEST_ONLY_load464_app';
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO load_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO load_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO load_app;
SQL
