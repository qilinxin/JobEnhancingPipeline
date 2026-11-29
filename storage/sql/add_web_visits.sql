-- Guest activity for the administrator's Visitors page.
-- The visitor value is a daily pseudonym; no network address is stored.
CREATE TABLE public.web_visits (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    event text NOT NULL,
    path text NOT NULL,
    visitor text NOT NULL,
    referrer text,
    user_agent text NOT NULL DEFAULT ''
);
CREATE INDEX web_visits_occurred_idx ON public.web_visits (occurred_at);
