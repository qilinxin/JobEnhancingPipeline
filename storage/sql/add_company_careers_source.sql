-- Company career pages are read from the job feeds of several applicant-tracking
-- platforms. Every posting address is on one of those platforms' hosts, and the
-- source has no single site to link, so a source may now be stored without a link.
ALTER TABLE public.job_sources ALTER COLUMN url DROP NOT NULL;
INSERT INTO public.job_sources (name, language, hosts, position) VALUES
    ('Company careers', 'english',
     '{job-boards.greenhouse.io,boards.greenhouse.io,jobs.lever.co,jobs.ashbyhq.com,apply.workable.com}', 8);
