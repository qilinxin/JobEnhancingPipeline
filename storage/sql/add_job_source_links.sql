-- The page on each board where its job postings are listed, for the Sources page.
ALTER TABLE public.job_sources ADD COLUMN url text CHECK (url LIKE 'https://%');
UPDATE public.job_sources SET url = CASE name
    WHEN 'SEEK' THEN 'https://www.seek.com.au/'
    WHEN 'LinkedIn' THEN 'https://www.linkedin.com/jobs/'
    WHEN 'Indeed' THEN 'https://au.indeed.com/'
    WHEN 'Yeeyi' THEN 'https://www.yeeyi.com/classified-advertisement/au/sydney/jobs/'
    WHEN 'FreeOZ' THEN 'https://www.freeoz.org/ibbs/forum-7075-1.html'
    WHEN 'Oursteps' THEN 'https://www.oursteps.com.au/bbs/forum.php?mod=forumdisplay&fid=140'
    WHEN 'Sydney Today' THEN 'https://www.sydneytoday.com/job_information-ha0-na0-ex0-hy5224'
END;
ALTER TABLE public.job_sources ALTER COLUMN url SET NOT NULL;
