-- High-Concurrency Financial Ledger Engine V2 Schema
-- PostgreSQL 16+ / Neon Serverless Direct Connection

CREATE TABLE IF NOT EXISTS Users (
    user_id SERIAL PRIMARY KEY,
    name VARCHAR(120) NOT NULL,
    email VARCHAR(255) UNIQUE NOT NULL,
    kyc_status VARCHAR(32) NOT NULL DEFAULT 'VERIFIED',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS Wallets (
    wallet_id SERIAL PRIMARY KEY,
    user_id INTEGER UNIQUE NOT NULL REFERENCES Users(user_id) ON DELETE CASCADE,
    balance_inr DECIMAL(12,2) NOT NULL CHECK (balance_inr >= 0),
    status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
    metadata TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
) WITH (fillfactor = 10);

ALTER TABLE Wallets ADD COLUMN IF NOT EXISTS metadata TEXT NOT NULL DEFAULT '';
ALTER TABLE Wallets ALTER COLUMN metadata SET STORAGE PLAIN;
ALTER TABLE Wallets SET (fillfactor = 10);

CREATE TABLE IF NOT EXISTS Transactions (
    txn_id SERIAL PRIMARY KEY,
    idempotency_key UUID UNIQUE NOT NULL,
    db_xact_id XID8 NOT NULL DEFAULT pg_current_xact_id(),
    sender_wallet INTEGER REFERENCES Wallets(wallet_id),
    receiver_wallet INTEGER REFERENCES Wallets(wallet_id),
    amount DECIMAL(12,2) NOT NULL CHECK (amount > 0),
    txn_type VARCHAR(32) NOT NULL,
    concurrency_mode VARCHAR(32) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS Audit_Ledger (
    audit_id SERIAL PRIMARY KEY,
    db_xact_id XID8 NOT NULL DEFAULT pg_current_xact_id(),
    wallet_id INTEGER NOT NULL REFERENCES Wallets(wallet_id),
    old_balance DECIMAL(12,2) NOT NULL,
    new_balance DECIMAL(12,2) NOT NULL,
    delta DECIMAL(12,2) NOT NULL,
    logged_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexes for transaction timeline lookups and audit reconciliation
CREATE INDEX IF NOT EXISTS idx_transactions_sender_created
    ON Transactions (sender_wallet, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_audit_ledger_wallet_xact
    ON Audit_Ledger (wallet_id, db_xact_id);

CREATE INDEX IF NOT EXISTS idx_transactions_xact_id
    ON Transactions (db_xact_id);

-- Split Trigger 1: Maintain updated_at before row update
CREATE OR REPLACE FUNCTION set_wallet_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at := NOW();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_wallets_set_updated_at ON Wallets;
CREATE TRIGGER trg_wallets_set_updated_at
    BEFORE UPDATE ON Wallets
    FOR EACH ROW
    EXECUTE FUNCTION set_wallet_updated_at();

-- Split Trigger 2: Log immutable balance changes into Audit_Ledger only when balance_inr changes
CREATE OR REPLACE FUNCTION log_wallet_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    INSERT INTO Audit_Ledger (
        db_xact_id,
        wallet_id,
        old_balance,
        new_balance,
        delta
    )
    VALUES (
        pg_current_xact_id(),
        NEW.wallet_id,
        OLD.balance_inr,
        NEW.balance_inr,
        NEW.balance_inr - OLD.balance_inr
    );
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_wallets_log_balance_change ON Wallets;
CREATE TRIGGER trg_wallets_log_balance_change
    AFTER UPDATE ON Wallets
    FOR EACH ROW
    WHEN (OLD.balance_inr IS DISTINCT FROM NEW.balance_inr)
    EXECUTE FUNCTION log_wallet_change();
