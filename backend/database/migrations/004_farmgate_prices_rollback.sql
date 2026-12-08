-- AgriVoice — Rollback for migration 004: drops public.farmgate_prices and its synced rows.
-- The rows can be recreated: re-apply 004 and redeploy the backend (the sync refills them).
-- Before running, deploy a backend version whose sync no longer writes farmgate_prices, or the
-- sync just logs an error each start (the chat falls back to retail prices either way).

BEGIN;

SET LOCAL lock_timeout = '5s';

DO $$
BEGIN
    IF current_user <> 'postgres' THEN
        RAISE EXCEPTION 'Run as postgres (the SQL Editor default), not %.', current_user;
    END IF;
    IF to_regclass('public.farmgate_prices') IS NULL THEN
        RAISE EXCEPTION 'public.farmgate_prices does not exist; nothing to roll back.';
    END IF;
END $$;

DROP TABLE public.farmgate_prices;   -- also drops its index and sequence

COMMIT;
