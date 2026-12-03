"""PostgreSQL lock-wait sampler and EXPLAIN (ANALYZE, BUFFERS) telemetry."""

from __future__ import annotations

from decimal import Decimal
import threading
import time
from typing import Any
import uuid

import psycopg

from backend.db import get_connect_kwargs, get_database_url, get_pool, reset_state


class LockWaitSampler:
    """Samples pg_stat_activity and pg_locks every 50ms on a dedicated connection."""

    def __init__(self, interval_sec: float = 0.05) -> None:
        self.interval_sec = interval_sec
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._samples: list[dict[str, Any]] = []
        self._start_time: float = 0.0

    def start(self) -> None:
        self._stop_event.clear()
        self._samples = []
        self._start_time = time.perf_counter()
        self._thread = threading.Thread(
            target=self._run,
            name="pg-lock-wait-sampler",
            daemon=True,
        )
        self._thread.start()

    def _run(self) -> None:
        url = get_database_url()
        kwargs = get_connect_kwargs(url)
        conn: psycopg.Connection[Any] | None = None
        try:
            conn = psycopg.connect(url, autocommit=True, **kwargs)
            while not self._stop_event.is_set():
                try:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            SELECT
                                (SELECT COUNT(*)
                                 FROM pg_stat_activity
                                 WHERE datname = current_database()
                                   AND pid <> pg_backend_pid()
                                   AND wait_event_type = 'Lock') AS lock_waits,
                                (SELECT COUNT(*)
                                 FROM pg_stat_activity
                                 WHERE datname = current_database()
                                   AND pid <> pg_backend_pid()
                                   AND state = 'active') AS active_sessions,
                                (SELECT COUNT(*)
                                 FROM pg_locks
                                 WHERE NOT granted) AS ungranted_locks;
                            """
                        )
                        row = cur.fetchone()
                    if row is not None:
                        elapsed_ms = round((time.perf_counter() - self._start_time) * 1000.0, 1)
                        self._samples.append(
                            {
                                "t_ms": elapsed_ms,
                                "lock_waits": int(row[0]),
                                "active_sessions": int(row[1]),
                                "ungranted_locks": int(row[2]),
                            }
                        )
                except Exception:
                    # Keep sampling resilient if a transient query error occurs
                    pass
                self._stop_event.wait(self.interval_sec)
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def stop(self) -> dict[str, Any]:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

        if not self._samples:
            return {
                "peak_lock_waits": 0,
                "avg_lock_waits": 0.0,
                "peak_ungranted_locks": 0,
                "peak_active_sessions": 0,
                "samples_collected": 0,
                "timeline": [],
            }

        lock_waits = [s["lock_waits"] for s in self._samples]
        ungranted = [s["ungranted_locks"] for s in self._samples]
        active = [s["active_sessions"] for s in self._samples]

        return {
            "peak_lock_waits": max(lock_waits),
            "avg_lock_waits": round(sum(lock_waits) / len(lock_waits), 2),
            "peak_ungranted_locks": max(ungranted),
            "peak_active_sessions": max(active),
            "samples_collected": len(self._samples),
            "timeline": self._samples[:120],
        }


def run_explain_plans() -> dict[str, Any]:
    """Capture live PostgreSQL EXPLAIN (ANALYZE, BUFFERS) plans without mutating ledger."""
    pessimistic_sql = (
        "EXPLAIN (ANALYZE, BUFFERS) "
        "SELECT balance_inr FROM Wallets WHERE wallet_id = 1 FOR UPDATE;"
    )
    atomic_cte_sql = """
    EXPLAIN (ANALYZE, BUFFERS)
    WITH debited AS (
        UPDATE Wallets
        SET balance_inr = balance_inr - %s
        WHERE wallet_id = %s
          AND balance_inr >= %s
        RETURNING wallet_id
    )
    INSERT INTO Transactions (
        idempotency_key,
        sender_wallet,
        receiver_wallet,
        amount,
        txn_type,
        concurrency_mode
    )
    SELECT %s, wallet_id, NULL, %s, 'WITHDRAWAL', 'atomic_cte'
    FROM debited
    ON CONFLICT (idempotency_key) DO NOTHING
    RETURNING txn_id;
    """.strip()

    with get_pool().connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM Wallets WHERE wallet_id = 1;")
            exists = cur.fetchone() is not None
        conn.commit()

    if not exists:
        reset_state(num_wallets=1, initial_balance=Decimal("1000.00"))

    probe_key = uuid.uuid4()
    probe_amount = Decimal("10.00")

    with get_pool().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(pessimistic_sql)
            pessimistic_lines = [row[0] for row in cur.fetchall()]
        conn.rollback()

        with conn.cursor() as cur:
            cur.execute(
                atomic_cte_sql,
                (
                    probe_amount,
                    1,
                    probe_amount,
                    probe_key,
                    probe_amount,
                ),
            )
            atomic_lines = [row[0] for row in cur.fetchall()]
        conn.rollback()

    return {
        "pessimistic_for_update": {
            "query": "SELECT balance_inr FROM Wallets WHERE wallet_id = 1 FOR UPDATE;",
            "plan": "\n".join(pessimistic_lines),
            "lines": pessimistic_lines,
        },
        "atomic_cte": {
            "query": (
                "WITH debited AS (UPDATE Wallets SET balance_inr = balance_inr - $1 "
                "WHERE wallet_id = $2 AND balance_inr >= $1 RETURNING wallet_id) "
                "INSERT INTO Transactions ... SELECT $3, wallet_id, ... FROM debited "
                "ON CONFLICT (idempotency_key) DO NOTHING RETURNING txn_id"
            ),
            "plan": "\n".join(atomic_lines),
            "lines": atomic_lines,
        },
    }
