-- Explicit fresh-only staging schema. No production migration hook.
-- Requires the independently verified existing flygram_relaunch.realm row.
CREATE TABLE flygram_relaunch.signup_grants(
 generation text NOT NULL CHECK(generation ~ '^[0-9a-f]{32}$'),
 grant_id text NOT NULL CHECK(grant_id ~ '^[A-Za-z0-9_-]{1,128}$'),
 phone text NOT NULL CHECK(phone ~ '^7986[0-9]{7}$'),
 PRIMARY KEY(generation,grant_id), UNIQUE(generation,phone)
);
-- Only the trusted native egress receipt writer may insert deliveries. auth_key_id
-- is exact, immutable and internal to PostgreSQL, never shared with a webhook.
CREATE TABLE flygram_relaunch.signup_deliveries(
 generation text NOT NULL,
 delivery_id text NOT NULL CHECK(delivery_id ~ '^[A-Za-z0-9_-]{1,128}$'),
 grant_id text NOT NULL, auth_key_id bigint NOT NULL,
 expires_at timestamptz NOT NULL,
 PRIMARY KEY(generation,delivery_id),
 UNIQUE(generation,grant_id,delivery_id),
 FOREIGN KEY(generation,grant_id) REFERENCES flygram_relaunch.signup_grants(generation,grant_id)
);
CREATE TABLE flygram_relaunch.signup_completions(
 generation text NOT NULL,
 grant_id text NOT NULL, delivery_id text NOT NULL,
 native_user_id bigint NOT NULL UNIQUE CHECK(native_user_id>0),
 phone text NOT NULL, auth_key_id bigint NOT NULL, completed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 relayed_at timestamptz,
 PRIMARY KEY(generation,grant_id), UNIQUE(generation,delivery_id), UNIQUE(generation,phone),
 FOREIGN KEY(generation,grant_id,delivery_id) REFERENCES flygram_relaunch.signup_deliveries(generation,grant_id,delivery_id)
);
