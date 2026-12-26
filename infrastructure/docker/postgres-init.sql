-- Initialize non-superuser application role for Row-Level Security enforcement
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'gnapak_app') THEN
        CREATE ROLE gnapak_app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD 'gnapak_dev_app';
    END IF;
END
$$;

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

GRANT USAGE, CREATE ON SCHEMA public TO gnapak_app;
ALTER DEFAULT PRIVILEGES FOR ROLE gnapak_admin IN SCHEMA public GRANT ALL ON TABLES TO gnapak_app;
ALTER DEFAULT PRIVILEGES FOR ROLE gnapak_admin IN SCHEMA public GRANT ALL ON SEQUENCES TO gnapak_app;
