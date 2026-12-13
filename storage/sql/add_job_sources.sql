-- Each job names the board it was read from, and each board has a language.
-- The Job Library uses the language to show the English or the Chinese boards.
CREATE TABLE public.job_sources (
    name text PRIMARY KEY,
    language text NOT NULL CHECK (language IN ('english', 'chinese')),
    hosts text[] NOT NULL DEFAULT '{}',
    position smallint NOT NULL UNIQUE
);
INSERT INTO public.job_sources (name, language, hosts, position) VALUES
    ('SEEK', 'english', '{www.seek.com.au,seek.com.au,au.seek.com}', 1),
    ('LinkedIn', 'english', '{www.linkedin.com,linkedin.com}', 2),
    ('Indeed', 'english', '{au.indeed.com}', 3),
    ('Yeeyi', 'chinese', '{www.yeeyi.com,yeeyi.com}', 4),
    ('FreeOZ', 'chinese', '{www.freeoz.org,freeoz.org}', 5),
    ('Oursteps', 'chinese', '{www.oursteps.com.au,oursteps.com.au}', 6),
    ('Sydney Today', 'chinese', '{www.sydneytoday.com,sydneytoday.com}', 7);

-- A posting address belongs to the source that lists its host.
-- A posting entered by hand has an address such as urn:manual:indeed:<name>.
CREATE FUNCTION public.job_source_for_url(url text) RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT name FROM public.job_sources
    WHERE lower(substring(url from '^https://([^/:?#]+)')) = ANY (hosts)
       OR lower(substring(url from '^urn:manual:([^:]+):')) = lower(name)
    ORDER BY position LIMIT 1
$$;

ALTER TABLE public.linkedin_jobs
    ADD COLUMN source text REFERENCES public.job_sources (name) ON UPDATE CASCADE;
UPDATE public.linkedin_jobs SET source = public.job_source_for_url(canonical_url);
ALTER TABLE public.linkedin_jobs ALTER COLUMN source SET NOT NULL;
CREATE INDEX linkedin_jobs_source_idx ON public.linkedin_jobs (source);

-- The source is set when a job is first stored, so no collector has to name it.
CREATE FUNCTION public.set_job_source() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.source := public.job_source_for_url(NEW.canonical_url);
    IF NEW.source IS NULL THEN
        RAISE EXCEPTION 'No job source lists the address %. Add its board to public.job_sources.', NEW.canonical_url;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER set_job_source BEFORE INSERT OR UPDATE OF canonical_url ON public.linkedin_jobs
    FOR EACH ROW EXECUTE FUNCTION public.set_job_source();
