-- AgriVoice — Migration 004: farmgate_prices table (PSA farmgate prices for the chat's offer checks)
--
-- What it adds:
--   public.farmgate_prices: one farmgate price per crop, region and month (what farmers are paid
--   at the farm, from PSA OpenSTAT). The backend's price sync fills it from backend/data/psa-farmgate
--   and the chat compares buyers' offers with it.
--
-- Access: the backend reads and writes with the service_role key; the app never reads this table
-- directly. So anon and authenticated get NO privileges (stricter than market_prices), RLS is on
-- with no policies (service_role bypasses RLS), and post-checks verify both.
--
-- What it does NOT change: market_prices or any other existing object.
--
-- Run: in the Supabase SQL Editor (paste and run all), or with psql. One transaction; any failed
-- check raises an error and nothing changes. Undo: 004_farmgate_prices_rollback.sql
-- After it: redeploy the backend (or run `python scraper.py`) so the sync fills the table, then
-- check with:  SELECT count(*), max(price_date) FROM public.farmgate_prices;

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';

-- 1. Preflight
DO $$
BEGIN
    IF current_user <> 'postgres' THEN
        RAISE EXCEPTION '004 must run as postgres (the SQL Editor default), not %.', current_user;
    END IF;
    IF (SELECT count(*) FROM pg_roles WHERE rolname IN ('anon', 'authenticated', 'service_role')) <> 3 THEN
        RAISE EXCEPTION 'Roles anon, authenticated and service_role must exist (is this the Supabase project?).';
    END IF;
    IF to_regclass('public.farmgate_prices') IS NOT NULL THEN
        RAISE EXCEPTION 'public.farmgate_prices already exists; 004 was applied before. Nothing changed.';
    END IF;
END $$;

-- 2. Table
CREATE TABLE public.farmgate_prices (
    id            BIGSERIAL PRIMARY KEY,
    crop_name     TEXT NOT NULL,                  -- same names as market_prices, e.g. "Rice", "Onion"
    region        TEXT NOT NULL,                  -- same spelling as market_prices, e.g. "Region IV-A"
    price_date    DATE NOT NULL,                  -- first day of the report month
    price_per_kg  NUMERIC(10, 2) NOT NULL CHECK (price_per_kg > 0),
    commodity     TEXT NOT NULL,                  -- PSA's item, e.g. "Palay [Paddy] Other Variety, dry ..."
    source        TEXT NOT NULL DEFAULT 'PSA OpenSTAT (farmgate)',
    updated_at    TIMESTAMPTZ,                    -- when the row was last synced
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One price per crop/region/month; the price sync upserts on these columns
CREATE UNIQUE INDEX uq_farmgate_prices_crop_region_date ON public.farmgate_prices (crop_name, region, price_date);

-- 3. Access: service_role only
ALTER TABLE public.farmgate_prices ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.farmgate_prices FROM PUBLIC, anon, authenticated;
REVOKE ALL ON SEQUENCE public.farmgate_prices_id_seq FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.farmgate_prices TO service_role;
GRANT USAGE, SELECT ON SEQUENCE public.farmgate_prices_id_seq TO service_role;

-- 4. Post-checks
DO $$
DECLARE r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
        IF has_table_privilege(r, 'public.farmgate_prices', 'SELECT')
           OR has_table_privilege(r, 'public.farmgate_prices', 'INSERT')
           OR has_table_privilege(r, 'public.farmgate_prices', 'UPDATE')
           OR has_table_privilege(r, 'public.farmgate_prices', 'DELETE')
           OR has_table_privilege(r, 'public.farmgate_prices', 'TRUNCATE')
           OR has_sequence_privilege(r, 'public.farmgate_prices_id_seq', 'USAGE') THEN
            RAISE EXCEPTION '% still has access to farmgate_prices; rolled back.', r;
        END IF;
    END LOOP;
    IF NOT (has_table_privilege('service_role', 'public.farmgate_prices', 'SELECT')
            AND has_table_privilege('service_role', 'public.farmgate_prices', 'INSERT')
            AND has_table_privilege('service_role', 'public.farmgate_prices', 'UPDATE')
            AND has_sequence_privilege('service_role', 'public.farmgate_prices_id_seq', 'USAGE')) THEN
        RAISE EXCEPTION 'service_role cannot read and write farmgate_prices; rolled back.';
    END IF;
    IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.farmgate_prices'::regclass) THEN
        RAISE EXCEPTION 'RLS is not enabled on farmgate_prices; rolled back.';
    END IF;
    RAISE NOTICE '004 OK: farmgate_prices created; service_role only, RLS on.';
END $$;

COMMIT;
