-- A hiring post in LinkedIn's search results has no address of its own, so it is
-- stored under urn:post:<source>:<digest of its text>, where <source> is the source's
-- name in lower case with hyphens for spaces. The source's link opens a post search.
INSERT INTO public.job_sources (name, language, hosts, position, url) VALUES
    ('LinkedIn posts', 'english', '{}', 9,
     'https://www.linkedin.com/search/results/content/?keywords=hiring%20software%20engineer%20sydney&sortBy=%22date_posted%22');

-- The address is read as $1: the bare name "url" would mean the job_sources column.
CREATE OR REPLACE FUNCTION public.job_source_for_url(url text) RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT name FROM public.job_sources
    WHERE lower(substring($1 from '^https://([^/:?#]+)')) = ANY (hosts)
       OR lower(substring($1 from '^urn:manual:([^:]+):')) = lower(name)
       OR lower(substring($1 from '^urn:post:([^:]+):')) = lower(replace(name, ' ', '-'))
    ORDER BY position LIMIT 1
$$;
