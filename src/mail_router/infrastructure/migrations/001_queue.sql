CREATE TABLE jobs (
    id uuid PRIMARY KEY,
    key_hash text UNIQUE,
    payload_hash text NOT NULL,
    email text,
    body text,
    state text NOT NULL DEFAULT 'queued'
        CHECK (state IN ('queued', 'processing', 'sending', 'sent', 'failed', 'uncertain')),
    attempts integer NOT NULL DEFAULT 0,
    recipient text,
    fallback boolean NOT NULL DEFAULT false,
    error text,
    available_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    CHECK ((state IN ('sent', 'failed', 'uncertain')) = (finished_at IS NOT NULL)),
    CHECK ((email IS NULL AND body IS NULL) = (finished_at IS NOT NULL))
);

CREATE INDEX jobs_active ON jobs (id) WHERE finished_at IS NULL;
CREATE INDEX jobs_ready ON jobs (available_at, id) WHERE state = 'queued';
CREATE INDEX jobs_leased ON jobs (available_at) WHERE state IN ('processing', 'sending');
CREATE INDEX jobs_finished ON jobs (finished_at) WHERE finished_at IS NOT NULL;

CREATE TABLE request_windows (
    client_hash text PRIMARY KEY,
    start_at timestamptz NOT NULL,
    requests integer NOT NULL
);
