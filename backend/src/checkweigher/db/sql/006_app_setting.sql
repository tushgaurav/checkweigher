-- Settings changed from the dashboard, one JSON document per area. No row = defaults of the API.

CREATE TABLE app_setting (
    key         text PRIMARY KEY,
    value       jsonb       NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now()
);
