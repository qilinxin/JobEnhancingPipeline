-- Each reply about an application: the confirmation that it arrived, a recruiter's message,
-- an interview invitation, an offer or a rejection. linkedin_jobs.outcome stays the current
-- state; these rows keep how it got there and when each message really arrived.
--
-- job_id has no foreign key on purpose: the cloud data sync truncates linkedin_jobs, and a
-- foreign key from a table outside that sync would stop it. Jobs are never deleted otherwise.
CREATE TABLE public.application_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id bigint NOT NULL,
    kind text NOT NULL CHECK (kind IN ('acknowledged', 'recruiter_call', 'interview', 'offer', 'rejected')),
    happened_at timestamptz NOT NULL,
    source text NOT NULL CHECK (source IN ('manual', 'gmail')),
    -- The mailbox's own id of the message, so reading the mailbox again stores nothing twice.
    message_id text,
    sender_domain text,
    subject text,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT application_event_once UNIQUE (job_id, message_id),
    CONSTRAINT email_event_has_message CHECK (source = 'manual' OR message_id IS NOT NULL)
);

CREATE INDEX application_events_job ON public.application_events (job_id, happened_at);

-- An outcome recorded before this table existed becomes its first event.
INSERT INTO public.application_events (job_id, kind, happened_at, source)
SELECT id, outcome, outcome_at, 'manual' FROM public.linkedin_jobs WHERE outcome IS NOT NULL;
