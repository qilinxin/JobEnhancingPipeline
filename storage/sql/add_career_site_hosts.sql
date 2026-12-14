-- Two company career sites are read from the companies' own hosts and not from an
-- applicant-tracking platform: Macquarie Group's site and TikTok's. A posting address
-- on either host belongs to the Company careers source.
UPDATE public.job_sources
SET hosts = hosts || ARRAY(
    SELECT host FROM unnest('{recruitment.macquarie.com,lifeattiktok.com}'::text[]) AS host
    WHERE host <> ALL (hosts))
WHERE name = 'Company careers';
