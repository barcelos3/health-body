#!/usr/bin/env bash
# Cria os papéis da aplicação. Idempotente: pode rodar de novo para trocar as senhas.
#
#   hb_migrator  dono das tabelas; roda as migrações (DDL). Só o Alembic usa.
#   hb_app       usado pela API; sem DDL, sem BYPASSRLS, sem superusuário.
#                Por isso as políticas de RLS valem sempre para a aplicação.
#   hb_worker    usado pelo worker (Fase 2); mesmas restrições, e só os privilégios que as migrações concedem
#                (documentos, eventos, chaves e consentimentos; nada de usuários nem sessões).
#
# No docker compose roda sozinho na primeira criação do volume (docker-entrypoint-initdb.d).
# Em volume já existente ou no CI: `make db-init` ou `bash infra/postgres/init/01-roles.sh`
# com PGHOST, PGPORT, PGUSER, PGPASSWORD e POSTGRES_DB apontando para o superusuário.
set -euo pipefail

: "${HB_MIGRATOR_PASSWORD:?defina HB_MIGRATOR_PASSWORD}"
: "${HB_APP_PASSWORD:?defina HB_APP_PASSWORD}"
: "${HB_WORKER_PASSWORD:?defina HB_WORKER_PASSWORD}"
DB="${POSTGRES_DB:?defina POSTGRES_DB}"
SUPER="${POSTGRES_USER:-${PGUSER:-postgres}}"

psql -v ON_ERROR_STOP=1 --username "$SUPER" --dbname "$DB" \
  -v migrator_pw="$HB_MIGRATOR_PASSWORD" -v app_pw="$HB_APP_PASSWORD" -v worker_pw="$HB_WORKER_PASSWORD" \
  -v dbname="$DB" <<'SQL'
SELECT format('CREATE ROLE hb_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS')
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'hb_migrator') \gexec
SELECT format('CREATE ROLE hb_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS')
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'hb_app') \gexec
SELECT format('CREATE ROLE hb_worker LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS')
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'hb_worker') \gexec

SELECT format('ALTER ROLE hb_migrator PASSWORD %L', :'migrator_pw') \gexec
SELECT format('ALTER ROLE hb_app PASSWORD %L', :'app_pw') \gexec
SELECT format('ALTER ROLE hb_worker PASSWORD %L', :'worker_pw') \gexec

SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'dbname') \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO hb_migrator, hb_app, hb_worker', :'dbname') \gexec

REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO hb_migrator;
GRANT USAGE ON SCHEMA public TO hb_app, hb_worker;

-- Tudo que o hb_migrator criar de agora em diante já nasce acessível ao hb_app para DML.
-- Restrições mais finas (ex.: audit_logs só INSERT e SELECT) são feitas nas migrações.
ALTER DEFAULT PRIVILEGES FOR ROLE hb_migrator IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO hb_app;
ALTER DEFAULT PRIVILEGES FOR ROLE hb_migrator IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO hb_app;
SQL

echo "papéis hb_migrator, hb_app e hb_worker prontos em $DB"
