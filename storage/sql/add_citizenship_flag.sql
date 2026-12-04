-- A posting that requires citizenship or permanent residency keeps its match score and carries a flag.
-- Only a clearance requirement still forces the score to zero.
BEGIN;
CREATE OR REPLACE FUNCTION public.enforce_citizenship_pr_score()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.citizenship_pr_required := public.requires_citizenship_pr(NEW.title || E'\n' || NEW.description);
    RETURN NEW;
END;
$$;
ALTER TABLE public.linkedin_job_captures DROP CONSTRAINT IF EXISTS citizenship_pr_zero_score;
COMMIT;
