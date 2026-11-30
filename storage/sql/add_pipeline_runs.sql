-- One row for each pipeline run: the two scheduled slots a day and any run started by hand.
-- Counts cover the captures saved by this run's collection runs.
CREATE TABLE public.pipeline_runs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    trigger text NOT NULL DEFAULT 'manual' CHECK (trigger IN ('scheduled', 'manual')),
    slot text,
    run_date date NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    status text NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'succeeded', 'partial', 'failed')),
    sources text[] NOT NULL DEFAULT '{}',
    min_score integer NOT NULL,
    stages jsonb NOT NULL DEFAULT '{}',
    source_results jsonb NOT NULL DEFAULT '{}',
    collection_run_ids bigint[] NOT NULL DEFAULT '{}',
    jobs_captured integer NOT NULL DEFAULT 0,
    new_jobs integer NOT NULL DEFAULT 0,
    jobs_scored integer NOT NULL DEFAULT 0,
    matches integer NOT NULL DEFAULT 0,
    document_sets integer NOT NULL DEFAULT 0,
    error_message text,
    CONSTRAINT pipeline_runs_finish_check CHECK ((status = 'running') = (finished_at IS NULL))
);
CREATE INDEX pipeline_runs_started_idx ON public.pipeline_runs (started_at DESC);
