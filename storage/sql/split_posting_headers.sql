-- Earlier LinkedIn captures stored the whole posting header in company and left location empty.
-- Give each capture its own company and location, as new captures are stored.
-- The row triggers stay off: the title and description do not change, so scores and duplicate links stand.
ALTER TABLE public.linkedin_job_captures DISABLE TRIGGER USER;
WITH headers AS (
    SELECT c.id, c.title, c.posted_label,
           ARRAY(SELECT btrim(line, E' \t\r ')
                 FROM regexp_split_to_table(c.company, E'\n') WITH ORDINALITY AS part(line, n)
                 WHERE btrim(line, E' \t\r ') <> '' ORDER BY n) AS lines
    FROM public.linkedin_job_captures AS c
    WHERE c.company <> '' AND COALESCE(c.location, '') = ''
), parsed AS (
    SELECT id, posted_label, lines,
           cardinality(lines) = 2 AND lines[1] = title AND position(' • ' in lines[2]) > 0 AS short_header,
           cardinality(lines) >= 3 AND lines[2] = title AND position(' · ' in lines[3]) > 0 AS long_header
    FROM headers
)
UPDATE public.linkedin_job_captures AS c
SET company = CASE WHEN p.short_header THEN split_part(p.lines[2], ' • ', 1) ELSE p.lines[1] END,
    location = CASE WHEN p.short_header THEN substring(p.lines[2] from position(' • ' in p.lines[2]) + 3)
                    ELSE split_part(p.lines[3], ' · ', 1) END,
    posted_label = CASE WHEN p.long_header AND COALESCE(p.posted_label, '') = ''
                             AND split_part(p.lines[3], ' · ', 2) ~* '\m(ago|just now)\M'
                        THEN split_part(p.lines[3], ' · ', 2) ELSE c.posted_label END
FROM parsed AS p
WHERE p.id = c.id AND (p.short_header OR p.long_header);
ALTER TABLE public.linkedin_job_captures ENABLE TRIGGER USER;
