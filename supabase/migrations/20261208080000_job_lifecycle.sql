ALTER TABLE crawl_runs
    DROP CONSTRAINT IF EXISTS crawl_runs_status_check;

ALTER TABLE crawl_runs
    ADD CONSTRAINT crawl_runs_status_check
        CHECK (status IN (
            'pending', 'running', 'success', 'partial', 'blocked', 'unavailable', 'failed'
        ));

ALTER TABLE crawl_runs
    ADD COLUMN IF NOT EXISTS stage TEXT
        CHECK (stage IS NULL OR stage IN (
            'validate', 'crawl', 'extract', 'validate_evidence',
            'score_and_narrative', 'persist', 'complete'
        )),
    ADD COLUMN IF NOT EXISTS progress SMALLINT
        CHECK (progress IS NULL OR progress BETWEEN 0 AND 100),
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ADD COLUMN IF NOT EXISTS error_code TEXT;
