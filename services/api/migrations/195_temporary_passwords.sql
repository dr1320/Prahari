-- An administrator can create a person in the console and reset a password.
-- Both hand out a temporary password. While this is set, that password signs
-- nobody in: it can only be exchanged for one the person chooses, and only
-- until the time here. NULL means the password is the person's own.
ALTER TABLE users ADD COLUMN IF NOT EXISTS temporary_password_expires_at TIMESTAMPTZ;
