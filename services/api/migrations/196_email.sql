-- Email: an organisation's own mail server, set in the console, and who gets what.
--
-- prahari_email_settings holds one row per tenant. A deployment that configures
-- SMTP_* in its environment and saves nothing here keeps using that.
--
-- prahari_email_subscriptions is what each person asked for, plus one row per
-- tenant with no user: a shared mailbox. Nobody has a row until they ask.
--
-- prahari_email_sent is what a subscription was already told about. Delivery is
-- decided by "not in here", never by a timestamp cursor, so an alert that is
-- committed late is still sent, and a mail server that was down for an hour
-- costs an hour and no alerts.
CREATE TABLE IF NOT EXISTS prahari_email_settings (
    tenant_id         UUID        PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
    host              TEXT        NOT NULL,
    port              INTEGER     NOT NULL CHECK (port BETWEEN 1 AND 65535),
    security          TEXT        NOT NULL CHECK (security IN ('starttls', 'tls', 'none')),
    auth_method       TEXT        NOT NULL CHECK (auth_method IN ('none', 'password', 'oauth2')),
    username          TEXT        NOT NULL DEFAULT '',
    secret_encrypted  TEXT,
    oauth_token_url   TEXT        NOT NULL DEFAULT '',
    oauth_client_id   TEXT        NOT NULL DEFAULT '',
    oauth_scope       TEXT        NOT NULL DEFAULT '',
    ca_certificate    TEXT        NOT NULL DEFAULT '',
    sender            TEXT        NOT NULL,
    sender_name       TEXT        NOT NULL DEFAULT '',
    reply_to          TEXT        NOT NULL DEFAULT '',
    console_url       TEXT        NOT NULL DEFAULT '',
    include_details   BOOLEAN     NOT NULL DEFAULT FALSE,
    last_sent_at      TIMESTAMPTZ,
    last_error        TEXT        NOT NULL DEFAULT '',
    last_error_at     TIMESTAMPTZ,
    updated_by        UUID,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS prahari_email_subscriptions (
    id             UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id      UUID        NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_id        UUID        REFERENCES users(id) ON DELETE CASCADE,
    addresses      TEXT[]      NOT NULL DEFAULT '{}',
    min_severity   TEXT        NOT NULL DEFAULT 'off' CHECK (min_severity IN ('off', 'critical', 'high', 'medium', 'low')),
    frequency      TEXT        NOT NULL DEFAULT 'immediate' CHECK (frequency IN ('immediate', 'hourly', 'daily')),
    approvals      BOOLEAN     NOT NULL DEFAULT FALSE,
    active_since   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_alerts_at TIMESTAMPTZ,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_email_subscription_user ON prahari_email_subscriptions (user_id) WHERE user_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_email_subscription_shared ON prahari_email_subscriptions (tenant_id) WHERE user_id IS NULL;

CREATE TABLE IF NOT EXISTS prahari_email_sent (
    subscription_id UUID        NOT NULL REFERENCES prahari_email_subscriptions(id) ON DELETE CASCADE,
    item_id         UUID        NOT NULL,
    tenant_id       UUID        NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    sent_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (subscription_id, item_id)
);
CREATE INDEX IF NOT EXISTS idx_email_sent_at ON prahari_email_sent (sent_at);

ALTER TABLE prahari_email_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE prahari_email_settings FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS prahari_email_settings_tenant ON prahari_email_settings;
CREATE POLICY prahari_email_settings_tenant ON prahari_email_settings
    USING (tenant_id = current_tenant_id() OR current_tenant_id() IS NULL)
    WITH CHECK (tenant_id = current_tenant_id() OR current_tenant_id() IS NULL);

ALTER TABLE prahari_email_subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE prahari_email_subscriptions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS prahari_email_subscriptions_tenant ON prahari_email_subscriptions;
CREATE POLICY prahari_email_subscriptions_tenant ON prahari_email_subscriptions
    USING (tenant_id = current_tenant_id() OR current_tenant_id() IS NULL)
    WITH CHECK (tenant_id = current_tenant_id() OR current_tenant_id() IS NULL);

ALTER TABLE prahari_email_sent ENABLE ROW LEVEL SECURITY;
ALTER TABLE prahari_email_sent FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS prahari_email_sent_tenant ON prahari_email_sent;
CREATE POLICY prahari_email_sent_tenant ON prahari_email_sent
    USING (tenant_id = current_tenant_id() OR current_tenant_id() IS NULL)
    WITH CHECK (tenant_id = current_tenant_id() OR current_tenant_id() IS NULL);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'prahari_app') THEN
        EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON prahari_email_settings, prahari_email_subscriptions, prahari_email_sent TO prahari_app';
    END IF;
END $$;
