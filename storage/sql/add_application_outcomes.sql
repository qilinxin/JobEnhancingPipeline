-- What came of an application. A job that was applied to and has no outcome is waiting
-- for a reply. The Applications page reads these columns to show which scores, sources
-- and companies lead to replies.
ALTER TABLE public.linkedin_jobs
    ADD COLUMN outcome text CHECK (outcome IN ('recruiter_call', 'interview', 'offer', 'rejected')),
    ADD COLUMN outcome_at timestamptz,
    ADD CONSTRAINT outcome_needs_application CHECK (outcome IS NULL OR applied_at IS NOT NULL);
