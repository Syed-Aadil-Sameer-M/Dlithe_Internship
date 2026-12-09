ALTER TABLE store_profiles
    ADD COLUMN IF NOT EXISTS marketing_gap_note TEXT
        CHECK (marketing_gap_note IS NULL OR length(marketing_gap_note) <= 400);
