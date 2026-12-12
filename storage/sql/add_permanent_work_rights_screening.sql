-- A posting that demands permanent work rights excludes the confirmed temporary 485 visa
-- exactly as a citizenship or permanent residency requirement does, so it carries the same flag.
-- Full or unrestricted work rights stay unflagged: the 485 visa meets them.
BEGIN;
CREATE OR REPLACE FUNCTION public.requires_citizenship_pr(job_text text)
RETURNS boolean LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE
    clause text;
    status_term text := '(Australian([ /-]+or[ /-]+(NZ|New Zealand))?[[:space:]]+citizens?(hip)?|permanent[[:space:]]+residen(ts?|cy)|\mPR\M)';
    work_rights text := '(work(ing)?[ -]+(rights?|authori[sz]ation|entitlements?|permission)|rights?[ ]+to[ ]+work|authori[sz]ation[ ]+to[ ]+work)';
    -- "Permanent" must describe the work rights themselves, never the role: "permanent role, full working rights" is no match.
    permanent_term text;
    any_term text;
    has_permanent boolean;
BEGIN
    permanent_term := '(\m(permanent|indefinite)([ ,/&-]+(and[ ]+)?(unrestricted|full|ongoing|Australian|local|legal|valid|full[ -]time))*[ ,]+' || work_rights
        || '|\m(authori[sz]ed|entitled|eligible|rights?|authori[sz]ation|permission)[ ]+to[ ]+(live[ ]+and[ ]+)?work[ ]+(in[ ]+(Australia|AU)[ ]+)?(permanently|indefinitely|on[ ]+an?[ ]+(permanent|indefinite|ongoing)[ ]+basis)'
        || '|' || work_rights || '[ ]+(in[ ]+(Australia|AU)[ ]+)?(permanently|indefinitely|on[ ]+an?[ ]+(permanent|indefinite|ongoing)[ ]+basis))';
    any_term := '(' || status_term || '|' || permanent_term || ')';
    FOR clause IN SELECT regexp_split_to_table(coalesce(job_text, ''), E'\\n|[.!?;][[:space:]]+') LOOP
        clause := regexp_replace(clause, '[[:space:]]+', ' ', 'g');
        has_permanent := clause ~* permanent_term;
        IF NOT has_permanent AND clause !~* status_term THEN CONTINUE; END IF;
        -- PR can also mean pull request; require residency context for the abbreviation.
        IF NOT has_permanent
           AND clause !~* '(citizen|permanent[[:space:]]+residen|Australian)'
           AND clause !~* '(must (hold|have).{0,15}\mPR\M|\mPR\M (is )?(required|mandatory)|only PR|PR holders)' THEN
            CONTINUE;
        END IF;
        -- An explicit visa/work-rights alternative also accepts the applicant's status.
        IF clause ~* '(or|including|accept|welcome).{0,100}(valid|appropriate|temporary|work|485).{0,35}visa'
           OR clause ~* '(or|including).{0,100}(work entitlements|unrestricted (Australian )?work(ing)? rights|full (Australian )?work(ing)? rights)' THEN
            CONTINUE;
        END IF;
        IF clause ~* (any_term || '.{0,20}(not required|not mandatory|not necessary|optional|preferred|desirable)')
           OR clause ~* ('(not require|do not require|no requirement for|no need for).{0,30}' || any_term)
           OR clause ~* ('(optional|preferred|desirable)[ :]{0,5}' || any_term) THEN
            CONTINUE;
        END IF;
        IF clause ~* '\m(must|required?|mandatory|only|essential|need)\M'
           OR (has_permanent AND clause ~* '\mrequires\M')
           OR clause ~* '(to be eligible|to be considered)'
           OR clause ~* ('^[[:space:]*•-]*' || any_term || '([ ]+in[ ]+Australia)?[[:space:][:punct:]]*$') THEN
            RETURN true;
        END IF;
    END LOOP;
    RETURN false;
END;
$$;

-- The trigger recomputes the flag from the posting text for every row whose answer changed.
UPDATE public.linkedin_job_captures SET citizenship_pr_required = citizenship_pr_required
WHERE citizenship_pr_required IS DISTINCT FROM public.requires_citizenship_pr(title || E'\n' || description);
COMMIT;
