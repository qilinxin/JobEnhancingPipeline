CREATE TABLE public.web_users (
    username text PRIMARY KEY,
    role text NOT NULL,
    password_hash text,
    enabled boolean NOT NULL DEFAULT true
);
CREATE TABLE public.web_permissions (
    role text NOT NULL,
    permission text NOT NULL,
    PRIMARY KEY (role, permission)
);
CREATE TABLE public.web_sessions (
    token_hash text PRIMARY KEY,
    username text NOT NULL REFERENCES public.web_users(username) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);
CREATE INDEX web_sessions_expiry_idx ON public.web_sessions (expires_at);
CREATE TABLE public.web_login_attempts (
    username text PRIMARY KEY REFERENCES public.web_users(username) ON DELETE CASCADE,
    window_start timestamptz NOT NULL,
    attempts integer NOT NULL
);
INSERT INTO public.web_users(username, role) VALUES ('william', 'admin'), ('guest', 'guest');
INSERT INTO public.web_permissions VALUES
    ('admin', 'jobs:private'), ('admin', 'jobs:write'),
    ('admin', 'portfolio:read'), ('guest', 'portfolio:read');
