"""Database connection pool, Neon Direct validation, schema setup, and reset helpers."""

from __future__ import annotations

import atexit
from decimal import Decimal
import logging
import os
from pathlib import Path
import threading
from typing import Any
from urllib.parse import urlparse
import warnings

from dotenv import load_dotenv
from psycopg_pool import ConnectionPool

ROOT_DIR = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT_DIR / "schema.sql"
_DB_URL_ENV_PRIORITY = (
    "DATABASE_URL_UNPOOLED",
    "POSTGRES_URL_NON_POOLING",
    "DATABASE_URL",
    "POSTGRES_URL",
)

logger = logging.getLogger("ledger.db")

_pool_lock = threading.Lock()
_pool: ConnectionPool | None = None


def _load_env_files() -> None:
    """Load .env.local first, then .env (without overriding already-set vars)."""
    load_dotenv(ROOT_DIR / ".env.local", override=False)
    load_dotenv(ROOT_DIR / ".env", override=False)


_load_env_files()


def _is_cloud_mode() -> bool:
    if os.getenv("VERCEL") == "1":
        return True
    env_mode = os.getenv("ENV_MODE", "cloud").strip().lower()
    return env_mode != "local"


def _resolve_database_url_with_source() -> tuple[str, str]:
    """Return (url, env_var_name) preferring unpooled Neon Direct connections."""
    for env_key in _DB_URL_ENV_PRIORITY:
        val = os.getenv(env_key, "").strip()
        if val:
            return val, env_key
    return "", ""


def get_database_url() -> str:
    _load_env_files()
    url, _ = _resolve_database_url_with_source()
    if not url:
        checked = ", ".join(_DB_URL_ENV_PRIORITY)
        raise RuntimeError(
            f"No database URL configured. Checked {checked} in environment, .env.local, and .env."
        )
    return url


def _validate_database_url(url: str) -> dict[str, Any]:
    parsed = urlparse(url)
    hostname = (parsed.hostname or "").lower()
    is_neon = "neon.tech" in hostname
    has_pooler = "-pooler" in hostname
    has_sslmode = "sslmode=" in (parsed.query or "").lower()

    if has_pooler:
        msg = (
            "DATABASE_URL uses a Neon '-pooler' hostname (PgBouncer transaction mode). "
            "Use Neon's Direct connection hostname instead; PgBouncer transaction mode "
            "breaks session isolation levels and pg_stat_activity lock monitoring."
        )
        logger.warning(msg)
        warnings.warn(msg, RuntimeWarning, stacklevel=2)

    return {
        "hostname": hostname,
        "is_neon": is_neon,
        "pooler_warning": has_pooler,
        "has_sslmode": has_sslmode,
    }


def get_connect_kwargs(url: str | None = None) -> dict[str, Any]:
    target_url = url or get_database_url()
    meta = _validate_database_url(target_url)
    kwargs: dict[str, Any] = {"prepare_threshold": None}
    if meta["is_neon"] and not meta["has_sslmode"]:
        kwargs["sslmode"] = "require"
    return kwargs


def get_runtime_config() -> dict[str, Any]:
    _load_env_files()
    cloud = _is_cloud_mode()
    min_size = 1 if cloud else 5
    max_size = 20 if cloud else 40
    max_workers = 20 if cloud else 40
    env_label = "NEON CLOUD" if cloud else "LOCAL DOCKER"

    url, source_var = _resolve_database_url_with_source()
    url_meta = (
        _validate_database_url(url)
        if url
        else {
            "hostname": "",
            "is_neon": False,
            "pooler_warning": False,
            "has_sslmode": False,
        }
    )

    recommended_defaults = (
        {
            "hot_row_requests": 60,
            "hot_row_balance": "300.00",
            "distributed_wallets": 500,
            "distributed_requests": 100,
            "deadlock_transfers": 40,
        }
        if cloud
        else {
            "hot_row_requests": 120,
            "hot_row_balance": "1000.00",
            "distributed_wallets": 500,
            "distributed_requests": 240,
            "deadlock_transfers": 60,
        }
    )

    return {
        "env_mode": "cloud" if cloud else "local",
        "env_label": env_label,
        "min_size": min_size,
        "max_size": max_size,
        "max_workers": max_workers,
        "database_configured": bool(url),
        "connection_env_var": source_var,
        "direct_connection": bool(url) and not url_meta["pooler_warning"],
        "is_neon": url_meta["is_neon"],
        "pooler_warning": url_meta["pooler_warning"],
        "hostname": url_meta["hostname"],
        "recommended_defaults": recommended_defaults,
    }


def get_pool() -> ConnectionPool:
    global _pool
    if _pool is not None:
        return _pool

    with _pool_lock:
        if _pool is None:
            url = get_database_url()
            cfg = get_runtime_config()
            kwargs = get_connect_kwargs(url)
            _pool = ConnectionPool(
                conninfo=url,
                min_size=cfg["min_size"],
                max_size=cfg["max_size"],
                open=True,
                kwargs=kwargs,
                timeout=30.0,
            )
    return _pool


def close_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None


atexit.register(close_pool)


def warmup_db() -> float:
    """Execute SELECT 1; to wake Neon serverless compute before timed runs."""
    import time

    start = time.perf_counter()
    with get_pool().connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1;")
            cur.fetchone()
        conn.commit()
    return round((time.perf_counter() - start) * 1000.0, 2)


def init_schema() -> None:
    """Apply schema.sql idempotently."""
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with get_pool().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()


def reset_state(
    num_wallets: int = 1,
    initial_balance: Decimal = Decimal("1000.00"),
) -> dict[str, Any]:
    """Reset ledger tables and seed num_wallets users and wallets atomically."""
    if num_wallets < 1:
        raise ValueError("num_wallets must be >= 1")
    if initial_balance < Decimal("0.00"):
        raise ValueError("initial_balance must be >= 0.00")

    quantized_balance = initial_balance.quantize(Decimal("0.01"))
    total_balance = (quantized_balance * num_wallets).quantize(Decimal("0.01"))

    with get_pool().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "TRUNCATE TABLE Audit_Ledger, Transactions, Wallets, Users RESTART IDENTITY CASCADE;"
            )
            cur.execute(
                """
                INSERT INTO Users (name, email, kyc_status)
                SELECT
                    'Ledger User ' || g,
                    'user' || g || '@ledger.local',
                    'VERIFIED'
                FROM generate_series(1, %s) AS g;
                """,
                (num_wallets,),
            )
            cur.execute(
                """
                INSERT INTO Wallets (user_id, balance_inr, status, metadata)
                SELECT
                    g,
                    %s,
                    'ACTIVE',
                    'wallet-page-pad-' || lpad(g::text, 5, '0') || '-' || repeat('P', 820)
                FROM generate_series(1, %s) AS g;
                """,
                (quantized_balance, num_wallets),
            )
            cur.execute("ANALYZE Wallets;")
            cur.execute("ANALYZE Transactions;")
        conn.commit()

    return {
        "num_wallets": num_wallets,
        "initial_balance_per_wallet": str(quantized_balance),
        "initial_total_balance": str(total_balance),
    }


def get_wallet_balance(wallet_id: int = 1) -> Decimal | None:
    """Fetch exact Decimal balance for a wallet."""
    with get_pool().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT balance_inr FROM Wallets WHERE wallet_id = %s;",
                (wallet_id,),
            )
            row = cur.fetchone()
        conn.commit()
    if row is None:
        return None
    return Decimal(row[0]).quantize(Decimal("0.01"))


def get_total_balance() -> Decimal:
    """Fetch exact Decimal sum of all Wallets.balance_inr."""
    with get_pool().connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(SUM(balance_inr), 0) FROM Wallets;")
            row = cur.fetchone()
        conn.commit()
    return Decimal(row[0]).quantize(Decimal("0.01"))
