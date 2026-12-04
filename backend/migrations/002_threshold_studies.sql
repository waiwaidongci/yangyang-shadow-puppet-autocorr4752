CREATE SEQUENCE threshold_seal_order;

CREATE TABLE threshold_studies (
    id uuid PRIMARY KEY,
    group_name text NOT NULL CHECK (char_length(group_name) BETWEEN 3 AND 80),
    state text NOT NULL DEFAULT 'sealed' CHECK (state IN ('sealed','awaiting_collection','revealed')),
    seal_order bigint NOT NULL UNIQUE DEFAULT nextval('threshold_seal_order'),
    candidates jsonb NOT NULL CHECK (jsonb_typeof(candidates) = 'array'),
    active_threshold double precision NOT NULL CHECK (active_threshold BETWEEN 0.45 AND 0.8),
    blind_venues jsonb NOT NULL CHECK (jsonb_typeof(blind_venues) = 'array'),
    tuning_venues jsonb NOT NULL CHECK (jsonb_typeof(tuning_venues) = 'array'),
    snapshot jsonb NOT NULL CHECK (jsonb_typeof(snapshot) = 'object'),
    status_detail jsonb NOT NULL DEFAULT '{}',
    seal_sha256 char(64) NOT NULL,
    sealed_by uuid REFERENCES users(id),
    sealed_at timestamptz NOT NULL DEFAULT now(),
    revealed_by uuid REFERENCES users(id),
    revealed_at timestamptz,
    result jsonb,
    signed_threshold double precision CHECK (signed_threshold BETWEEN 0.45 AND 0.8),
    request_key text,
    UNIQUE (sealed_by, request_key),
    CHECK ((state = 'revealed') = (result IS NOT NULL AND revealed_at IS NOT NULL))
);

CREATE TABLE threshold_ledger (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    study_id uuid NOT NULL UNIQUE REFERENCES threshold_studies(id),
    threshold double precision NOT NULL CHECK (threshold BETWEEN 0.45 AND 0.8),
    seal_sha256 char(64) NOT NULL,
    signed_by uuid REFERENCES users(id),
    signed_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX threshold_studies_state ON threshold_studies (state, seal_order);
