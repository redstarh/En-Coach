-- Shared ohmyenglish DB safety rule:
-- Never infer ownership from a public-table name and never move public tables.
-- En-Coach tables are created as en_coach.ec_* by 001, so this migration is an
-- intentional no-op retained only to preserve the historical migration order.
DO $$
BEGIN
    RAISE NOTICE '002 is intentionally a no-op on the shared database';
END $$;
