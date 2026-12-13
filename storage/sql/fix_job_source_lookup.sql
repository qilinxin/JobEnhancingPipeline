-- Since job_sources gained its url column, the bare name "url" inside
-- job_source_for_url meant that column instead of the address passed in, so every
-- new posting was given the first source. The address is now read as $1, and the
-- postings stored in the meantime get the source their address names.
CREATE OR REPLACE FUNCTION public.job_source_for_url(url text) RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT name FROM public.job_sources
    WHERE lower(substring($1 from '^https://([^/:?#]+)')) = ANY (hosts)
       OR lower(substring($1 from '^urn:manual:([^:]+):')) = lower(name)
    ORDER BY position LIMIT 1
$$;

UPDATE public.linkedin_jobs
SET source = public.job_source_for_url(canonical_url)
WHERE public.job_source_for_url(canonical_url) IS NOT NULL
  AND source IS DISTINCT FROM public.job_source_for_url(canonical_url);
