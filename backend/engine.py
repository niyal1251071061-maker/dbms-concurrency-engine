"""High-concurrency financial ledger engine, deadlock arena, and 4-point ACID auditor."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
import math
import random
import threading
import time
from typing import Any, Callable
import uuid

import psycopg
from psycopg import IsolationLevel
from psycopg.errors import (
    CheckViolation,
    DeadlockDetected,
    SerializationFailure,
    UniqueViolation,
)
from psycopg.pq import TransactionStatus

from backend.db import (
    get_pool,
    get_runtime_config,
    get_total_balance,
    get_wallet_balance,
    reset_state,
    warmup_db,
)
from backend.telemetry import LockWaitSampler

MAX_RETRIES = 12


class TxnStatus(str, Enum):
    COMMITTED = "COMMITTED"
    INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"
    RETRY_EXHAUSTED = "RETRY_EXHAUSTED"
    DEADLOCK_ABORTED = "DEADLOCK_ABORTED"
    DUPLICATE_IDEMPOTENT = "DUPLICATE_IDEMPOTENT"


@dataclass(frozen=True)
class TxnResult:
    status: TxnStatus
    retries: int
    latency_ms: float


def percentile(values: list[float], p: float) -> float:
    """Pure-Python linear-interpolated percentile (no numpy dependency)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 2)
    rank = (p / 100.0) * (len(ordered) - 1)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return round(ordered[lower], 2)
    weight = rank - lower
    val = ordered[lower] * (1.0 - weight) + ordered[upper] * weight
    return round(val, 2)


def _quantize(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"))


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000.0, 2)


def _full_jitter_sleep(attempt: int) -> None:
    cap = min(0.5, 0.02 * (2**attempt))
    time.sleep(random.uniform(0.0, cap))


# ---------------------------------------------------------------------------
# Four Withdrawal Concurrency Models
# ---------------------------------------------------------------------------


def withdraw_baseline(
    wallet_id: int,
    amount: Decimal,
    idempotency_key: uuid.UUID,
) -> TxnResult:
    """READ COMMITTED unprotected read-modify-write (susceptible to lost updates)."""
    start = time.perf_counter()
    amt = _quantize(amount)

    with get_pool().connection() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM Transactions WHERE idempotency_key = %s;",
                    (idempotency_key,),
                )
                if cur.fetchone() is not None:
                    conn.rollback()
                    return TxnResult(TxnStatus.DUPLICATE_IDEMPOTENT, 0, _elapsed_ms(start))

                cur.execute(
                    "SELECT balance_inr FROM Wallets WHERE wallet_id = %s;",
                    (wallet_id,),
                )
                row = cur.fetchone()
                if row is None:
                    conn.rollback()
                    return TxnResult(TxnStatus.INSUFFICIENT_FUNDS, 0, _elapsed_ms(start))

                balance = _quantize(Decimal(row[0]))
                if balance < amt:
                    conn.rollback()
                    return TxnResult(TxnStatus.INSUFFICIENT_FUNDS, 0, _elapsed_ms(start))

                new_balance = _quantize(balance - amt)
                cur.execute(
                    "UPDATE Wallets SET balance_inr = %s WHERE wallet_id = %s;",
                    (new_balance, wallet_id),
                )
                cur.execute(
                    """
                    INSERT INTO Transactions (
                        idempotency_key,
                        sender_wallet,
                        receiver_wallet,
                        amount,
                        txn_type,
                        concurrency_mode
                    )
                    VALUES (%s, %s, NULL, %s, 'WITHDRAWAL', 'baseline');
                    """,
                    (idempotency_key, wallet_id, amt),
                )
            conn.commit()
            return TxnResult(TxnStatus.COMMITTED, 0, _elapsed_ms(start))
        except UniqueViolation:
            conn.rollback()
            return TxnResult(TxnStatus.DUPLICATE_IDEMPOTENT, 0, _elapsed_ms(start))
        except CheckViolation:
            conn.rollback()
            return TxnResult(TxnStatus.INSUFFICIENT_FUNDS, 0, _elapsed_ms(start))


def withdraw_pessimistic(
    wallet_id: int,
    amount: Decimal,
    idempotency_key: uuid.UUID,
) -> TxnResult:
    """READ COMMITTED with SELECT ... FOR UPDATE row-level pessimistic lock."""
    start = time.perf_counter()
    amt = _quantize(amount)

    with get_pool().connection() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT balance_inr FROM Wallets WHERE wallet_id = %s FOR UPDATE;",
                    (wallet_id,),
                )
                row = cur.fetchone()
                if row is None:
                    conn.rollback()
                    return TxnResult(TxnStatus.INSUFFICIENT_FUNDS, 0, _elapsed_ms(start))

                balance = _quantize(Decimal(row[0]))
                if balance < amt:
                    cur.execute(
                        "SELECT 1 FROM Transactions WHERE idempotency_key = %s;",
                        (idempotency_key,),
                    )
                    is_dup = cur.fetchone() is not None
                    conn.rollback()
                    return TxnResult(
                        TxnStatus.DUPLICATE_IDEMPOTENT if is_dup else TxnStatus.INSUFFICIENT_FUNDS,
                        0,
                        _elapsed_ms(start),
                    )

                cur.execute(
                    """
                    INSERT INTO Transactions (
                        idempotency_key,
                        sender_wallet,
                        receiver_wallet,
                        amount,
                        txn_type,
                        concurrency_mode
                    )
                    VALUES (%s, %s, NULL, %s, 'WITHDRAWAL', 'pessimistic')
                    ON CONFLICT (idempotency_key) DO NOTHING
                    RETURNING txn_id;
                    """,
                    (idempotency_key, wallet_id, amt),
                )
                if cur.fetchone() is None:
                    conn.rollback()
                    return TxnResult(TxnStatus.DUPLICATE_IDEMPOTENT, 0, _elapsed_ms(start))

                cur.execute(
                    "UPDATE Wallets SET balance_inr = balance_inr - %s WHERE wallet_id = %s;",
                    (amt, wallet_id),
                )
            conn.commit()
            return TxnResult(TxnStatus.COMMITTED, 0, _elapsed_ms(start))
        except UniqueViolation:
            conn.rollback()
            return TxnResult(TxnStatus.DUPLICATE_IDEMPOTENT, 0, _elapsed_ms(start))
        except CheckViolation:
            conn.rollback()
            return TxnResult(TxnStatus.INSUFFICIENT_FUNDS, 0, _elapsed_ms(start))


def withdraw_optimistic(
    wallet_id: int,
    amount: Decimal,
    idempotency_key: uuid.UUID,
) -> TxnResult:
    """SERIALIZABLE Snapshot Isolation (SSI) without FOR UPDATE + jittered retry."""
    start = time.perf_counter()
    amt = _quantize(amount)

    with get_pool().connection() as conn:
        try:
            conn.isolation_level = IsolationLevel.SERIALIZABLE
            for attempt in range(MAX_RETRIES + 1):
                try:
                    with conn.transaction():
                        with conn.cursor() as cur:
                            cur.execute(
                                "SELECT balance_inr FROM Wallets WHERE wallet_id = %s;",
                                (wallet_id,),
                            )
                            row = cur.fetchone()
                            if row is None:
                                return TxnResult(
                                    TxnStatus.INSUFFICIENT_FUNDS,
                                    attempt,
                                    _elapsed_ms(start),
                                )

                            balance = _quantize(Decimal(row[0]))
                            if balance < amt:
                                return TxnResult(
                                    TxnStatus.INSUFFICIENT_FUNDS,
                                    attempt,
                                    _elapsed_ms(start),
                                )

                            cur.execute(
                                "UPDATE Wallets SET balance_inr = balance_inr - %s WHERE wallet_id = %s;",
                                (amt, wallet_id),
                            )
                            cur.execute(
                                """
                                INSERT INTO Transactions (
                                    idempotency_key,
                                    sender_wallet,
                                    receiver_wallet,
                                    amount,
                                    txn_type,
                                    concurrency_mode
                                )
                                VALUES (%s, %s, NULL, %s, 'WITHDRAWAL', 'optimistic');
                                """,
                                (idempotency_key, wallet_id, amt),
                            )
                    return TxnResult(TxnStatus.COMMITTED, attempt, _elapsed_ms(start))
                except (SerializationFailure, DeadlockDetected):
                    if attempt >= MAX_RETRIES:
                        return TxnResult(
                            TxnStatus.RETRY_EXHAUSTED,
                            MAX_RETRIES,
                            _elapsed_ms(start),
                        )
                    _full_jitter_sleep(attempt)
                except UniqueViolation:
                    return TxnResult(
                        TxnStatus.DUPLICATE_IDEMPOTENT,
                        attempt,
                        _elapsed_ms(start),
                    )
                except CheckViolation:
                    return TxnResult(
                        TxnStatus.INSUFFICIENT_FUNDS,
                        attempt,
                        _elapsed_ms(start),
                    )
            return TxnResult(TxnStatus.RETRY_EXHAUSTED, MAX_RETRIES, _elapsed_ms(start))
        finally:
            if conn.info.transaction_status != TransactionStatus.IDLE:
                conn.rollback()
            conn.isolation_level = None


def withdraw_atomic_cte(
    wallet_id: int,
    amount: Decimal,
    idempotency_key: uuid.UUID,
) -> TxnResult:
    """READ COMMITTED single-CTE atomic debit + idempotent transaction insert."""
    start = time.perf_counter()
    amt = _quantize(amount)

    with get_pool().connection() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    WITH debited AS (
                        UPDATE Wallets
                        SET balance_inr = balance_inr - %(amount)s
                        WHERE wallet_id = %(wallet_id)s
                          AND balance_inr >= %(amount)s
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
                    SELECT %(key)s, wallet_id, NULL, %(amount)s, 'WITHDRAWAL', 'atomic_cte'
                    FROM debited
                    ON CONFLICT (idempotency_key) DO NOTHING
                    RETURNING txn_id;
                    """,
                    {
                        "amount": amt,
                        "wallet_id": wallet_id,
                        "key": idempotency_key,
                    },
                )
                row = cur.fetchone()
                if row is not None:
                    conn.commit()
                    return TxnResult(TxnStatus.COMMITTED, 0, _elapsed_ms(start))

                conn.rollback()
                cur.execute(
                    "SELECT 1 FROM Transactions WHERE idempotency_key = %s;",
                    (idempotency_key,),
                )
                is_dup = cur.fetchone() is not None
                conn.commit()
                if is_dup:
                    return TxnResult(TxnStatus.DUPLICATE_IDEMPOTENT, 0, _elapsed_ms(start))
                return TxnResult(TxnStatus.INSUFFICIENT_FUNDS, 0, _elapsed_ms(start))
        except UniqueViolation:
            conn.rollback()
            return TxnResult(TxnStatus.DUPLICATE_IDEMPOTENT, 0, _elapsed_ms(start))
        except CheckViolation:
            conn.rollback()
            return TxnResult(TxnStatus.INSUFFICIENT_FUNDS, 0, _elapsed_ms(start))


WITHDRAWAL_MODELS: dict[str, Callable[[int, Decimal, uuid.UUID], TxnResult]] = {
    "baseline": withdraw_baseline,
    "pessimistic": withdraw_pessimistic,
    "optimistic": withdraw_optimistic,
    "atomic_cte": withdraw_atomic_cte,
}


# ---------------------------------------------------------------------------
# Deadlock Arena Transfers (Unordered vs Ordered Lock Acquisition)
# ---------------------------------------------------------------------------


def transfer_unordered(
    from_wallet: int,
    to_wallet: int,
    amount: Decimal,
    idempotency_key: uuid.UUID,
) -> TxnResult:
    """Lock from_wallet then to_wallet (triggers real 40P01 deadlocks under reverse traffic)."""
    start = time.perf_counter()
    amt = _quantize(amount)

    with get_pool().connection() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT balance_inr FROM Wallets WHERE wallet_id = %s FOR UPDATE;",
                    (from_wallet,),
                )
                sender_row = cur.fetchone()
                cur.execute(
                    "SELECT balance_inr FROM Wallets WHERE wallet_id = %s FOR UPDATE;",
                    (to_wallet,),
                )
                receiver_row = cur.fetchone()

                if sender_row is None or receiver_row is None:
                    conn.rollback()
                    return TxnResult(TxnStatus.INSUFFICIENT_FUNDS, 0, _elapsed_ms(start))

                cur.execute(
                    "SELECT 1 FROM Transactions WHERE idempotency_key = %s;",
                    (idempotency_key,),
                )
                if cur.fetchone() is not None:
                    conn.rollback()
                    return TxnResult(TxnStatus.DUPLICATE_IDEMPOTENT, 0, _elapsed_ms(start))

                sender_balance = _quantize(Decimal(sender_row[0]))
                if sender_balance < amt:
                    conn.rollback()
                    return TxnResult(TxnStatus.INSUFFICIENT_FUNDS, 0, _elapsed_ms(start))

                cur.execute(
                    """
                    INSERT INTO Transactions (
                        idempotency_key,
                        sender_wallet,
                        receiver_wallet,
                        amount,
                        txn_type,
                        concurrency_mode
                    )
                    VALUES (%s, %s, %s, %s, 'TRANSFER', 'unordered')
                    ON CONFLICT (idempotency_key) DO NOTHING
                    RETURNING txn_id;
                    """,
                    (idempotency_key, from_wallet, to_wallet, amt),
                )
                if cur.fetchone() is None:
                    conn.rollback()
                    return TxnResult(TxnStatus.DUPLICATE_IDEMPOTENT, 0, _elapsed_ms(start))

                cur.execute(
                    "UPDATE Wallets SET balance_inr = balance_inr - %s WHERE wallet_id = %s;",
                    (amt, from_wallet),
                )
                cur.execute(
                    "UPDATE Wallets SET balance_inr = balance_inr + %s WHERE wallet_id = %s;",
                    (amt, to_wallet),
                )
            conn.commit()
            return TxnResult(TxnStatus.COMMITTED, 0, _elapsed_ms(start))
        except DeadlockDetected:
            conn.rollback()
            return TxnResult(TxnStatus.DEADLOCK_ABORTED, 0, _elapsed_ms(start))
        except UniqueViolation:
            conn.rollback()
            return TxnResult(TxnStatus.DUPLICATE_IDEMPOTENT, 0, _elapsed_ms(start))
        except CheckViolation:
            conn.rollback()
            return TxnResult(TxnStatus.INSUFFICIENT_FUNDS, 0, _elapsed_ms(start))


def transfer_ordered(
    from_wallet: int,
    to_wallet: int,
    amount: Decimal,
    idempotency_key: uuid.UUID,
) -> TxnResult:
    """Lock min(from_wallet, to_wallet) then max(from_wallet, to_wallet) (0 deadlocks)."""
    start = time.perf_counter()
    amt = _quantize(amount)
    first_id = min(from_wallet, to_wallet)
    second_id = max(from_wallet, to_wallet)

    with get_pool().connection() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT wallet_id, balance_inr FROM Wallets WHERE wallet_id = %s FOR UPDATE;",
                    (first_id,),
                )
                first_row = cur.fetchone()
                if first_id != second_id:
                    cur.execute(
                        "SELECT wallet_id, balance_inr FROM Wallets WHERE wallet_id = %s FOR UPDATE;",
                        (second_id,),
                    )
                    second_row = cur.fetchone()
                else:
                    second_row = first_row

                if first_row is None or second_row is None:
                    conn.rollback()
                    return TxnResult(TxnStatus.INSUFFICIENT_FUNDS, 0, _elapsed_ms(start))

                balances = {
                    int(first_row[0]): _quantize(Decimal(first_row[1])),
                    int(second_row[0]): _quantize(Decimal(second_row[1])),
                }

                cur.execute(
                    "SELECT 1 FROM Transactions WHERE idempotency_key = %s;",
                    (idempotency_key,),
                )
                if cur.fetchone() is not None:
                    conn.rollback()
                    return TxnResult(TxnStatus.DUPLICATE_IDEMPOTENT, 0, _elapsed_ms(start))

                if balances[from_wallet] < amt:
                    conn.rollback()
                    return TxnResult(TxnStatus.INSUFFICIENT_FUNDS, 0, _elapsed_ms(start))

                cur.execute(
                    """
                    INSERT INTO Transactions (
                        idempotency_key,
                        sender_wallet,
                        receiver_wallet,
                        amount,
                        txn_type,
                        concurrency_mode
                    )
                    VALUES (%s, %s, %s, %s, 'TRANSFER', 'ordered')
                    ON CONFLICT (idempotency_key) DO NOTHING
                    RETURNING txn_id;
                    """,
                    (idempotency_key, from_wallet, to_wallet, amt),
                )
                if cur.fetchone() is None:
                    conn.rollback()
                    return TxnResult(TxnStatus.DUPLICATE_IDEMPOTENT, 0, _elapsed_ms(start))

                cur.execute(
                    "UPDATE Wallets SET balance_inr = balance_inr - %s WHERE wallet_id = %s;",
                    (amt, from_wallet),
                )
                cur.execute(
                    "UPDATE Wallets SET balance_inr = balance_inr + %s WHERE wallet_id = %s;",
                    (amt, to_wallet),
                )
            conn.commit()
            return TxnResult(TxnStatus.COMMITTED, 0, _elapsed_ms(start))
        except DeadlockDetected:
            conn.rollback()
            return TxnResult(TxnStatus.DEADLOCK_ABORTED, 0, _elapsed_ms(start))
        except UniqueViolation:
            conn.rollback()
            return TxnResult(TxnStatus.DUPLICATE_IDEMPOTENT, 0, _elapsed_ms(start))
        except CheckViolation:
            conn.rollback()
            return TxnResult(TxnStatus.INSUFFICIENT_FUNDS, 0, _elapsed_ms(start))


# ---------------------------------------------------------------------------
# 4-Point Automated ACID Invariant Auditor
# ---------------------------------------------------------------------------


def verify_invariants(
    initial_total_balance: Decimal,
    mode: str = "withdrawal",
) -> dict[str, Any]:
    """Execute the 4-point PostgreSQL ACID invariant audit with exact Decimal math."""
    init_total = _quantize(initial_total_balance)

    with get_pool().connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(SUM(balance_inr), 0) FROM Wallets;")
            final_total = _quantize(Decimal(cur.fetchone()[0]))

            cur.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM Transactions WHERE txn_type = 'WITHDRAWAL';"
            )
            committed_debits = _quantize(Decimal(cur.fetchone()[0]))

            cur.execute("SELECT COUNT(*) FROM Transactions;")
            txn_count = int(cur.fetchone()[0])

            cur.execute("SELECT COUNT(*) FROM Audit_Ledger;")
            audit_count = int(cur.fetchone()[0])

            cur.execute("SELECT COALESCE(SUM(delta), 0) FROM Audit_Ledger;")
            audit_delta_sum = _quantize(Decimal(cur.fetchone()[0]))

            cur.execute(
                """
                SELECT COUNT(*)
                FROM Audit_Ledger a
                WHERE NOT EXISTS (
                    SELECT 1 FROM Transactions t WHERE t.db_xact_id = a.db_xact_id
                );
                """
            )
            orphan_audit_count = int(cur.fetchone()[0])
        conn.commit()

    if mode == "transfer":
        expected_total = init_total
        expected_audit_count = txn_count * 2
    else:
        expected_total = _quantize(init_total - committed_debits)
        expected_audit_count = txn_count

    actual_balance_change = _quantize(final_total - init_total)

    inv1 = final_total == expected_total
    inv2 = audit_count == expected_audit_count
    inv3 = audit_delta_sum == actual_balance_change
    inv4 = orphan_audit_count == 0

    invariants = [
        {
            "id": 1,
            "name": "Balance Conservation",
            "passed": inv1,
            "expected": str(expected_total),
            "actual": str(final_total),
            "detail": (
                f"SUM(Wallets.balance_inr) = ₹{final_total} vs expected ₹{expected_total}"
            ),
        },
        {
            "id": 2,
            "name": "Audit Completeness",
            "passed": inv2,
            "expected": expected_audit_count,
            "actual": audit_count,
            "detail": (
                f"COUNT(Audit_Ledger) = {audit_count} vs expected {expected_audit_count} "
                f"({txn_count} committed txns)"
            ),
        },
        {
            "id": 3,
            "name": "Delta Reconciliation",
            "passed": inv3,
            "expected": str(actual_balance_change),
            "actual": str(audit_delta_sum),
            "detail": (
                f"SUM(Audit_Ledger.delta) = ₹{audit_delta_sum} vs net change ₹{actual_balance_change}"
            ),
        },
        {
            "id": 4,
            "name": "Zero Orphan Writes",
            "passed": inv4,
            "expected": 0,
            "actual": orphan_audit_count,
            "detail": (
                f"{orphan_audit_count} Audit_Ledger rows without a matching Transactions.db_xact_id"
            ),
        },
    ]

    return {
        "all_passed": inv1 and inv2 and inv3 and inv4,
        "initial_total_balance": str(init_total),
        "final_total_balance": str(final_total),
        "expected_total_balance": str(expected_total),
        "committed_debits": str(committed_debits),
        "txn_count": txn_count,
        "audit_count": audit_count,
        "orphan_audit_count": orphan_audit_count,
        "invariants": invariants,
    }


# ---------------------------------------------------------------------------
# Concurrent Wave Harness & Benchmark Suite Runners (Suites A - D)
# ---------------------------------------------------------------------------


def _execute_barrier_waves(
    jobs: list[Callable[[], TxnResult]],
    max_workers: int,
) -> tuple[list[TxnResult], float]:
    """Run jobs in synchronized threading.Barrier waves so threads collide on PostgreSQL."""
    results: list[TxnResult] = []
    start = time.perf_counter()

    for idx in range(0, len(jobs), max_workers):
        wave = jobs[idx : idx + max_workers]
        barrier = threading.Barrier(len(wave))

        def _worker(fn: Callable[[], TxnResult], b: threading.Barrier) -> TxnResult:
            try:
                b.wait(timeout=15.0)
            except threading.BrokenBarrierError:
                pass
            return fn()

        with ThreadPoolExecutor(max_workers=len(wave)) as executor:
            futures = [executor.submit(_worker, job, barrier) for job in wave]
            for fut in as_completed(futures):
                results.append(fut.result())

    total_sec = max(time.perf_counter() - start, 0.0001)
    return results, total_sec


def _summarize_results(
    results: list[TxnResult],
    total_sec: float,
    telemetry: dict[str, Any],
    warmup_ms: float,
    audit: dict[str, Any],
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    latencies = [r.latency_ms for r in results]
    total_retries = sum(r.retries for r in results)
    counts = {status.value: 0 for status in TxnStatus}
    for r in results:
        counts[r.status.value] += 1

    committed_count = counts[TxnStatus.COMMITTED.value]
    tps = round(len(results) / total_sec, 2)
    committed_tps = round(committed_count / total_sec, 2)

    payload: dict[str, Any] = {
        "total_requests": len(results),
        "duration_sec": round(total_sec, 3),
        "warmup_ms": warmup_ms,
        "tps": tps,
        "committed_tps": committed_tps,
        "p50_latency_ms": percentile(latencies, 50.0),
        "p95_latency_ms": percentile(latencies, 95.0),
        "p99_latency_ms": percentile(latencies, 99.0),
        "total_retries": total_retries,
        "status_counts": counts,
        "telemetry": telemetry,
        "audit": audit,
    }
    if extra:
        payload.update(extra)
    return payload


def run_hot_row_suite(
    model: str,
    num_requests: int = 120,
    debit_amount: Decimal = Decimal("10.00"),
    initial_balance: Decimal = Decimal("1000.00"),
) -> dict[str, Any]:
    """Suite A: Single-wallet hot-row contention across 100-150 concurrent debits."""
    if model not in WITHDRAWAL_MODELS:
        raise ValueError(f"Unknown model: {model}")

    cfg = get_runtime_config()
    amt = _quantize(debit_amount)
    init_bal = _quantize(initial_balance)
    reset_state(num_wallets=1, initial_balance=init_bal)
    warmup_ms = warmup_db()

    fn = WITHDRAWAL_MODELS[model]
    keys = [uuid.uuid4() for _ in range(num_requests)]
    jobs = [
        (lambda k=key: fn(1, amt, k))
        for key in keys
    ]

    sampler = LockWaitSampler(interval_sec=0.05)
    sampler.start()
    try:
        results, total_sec = _execute_barrier_waves(jobs, cfg["max_workers"])
    finally:
        telemetry = sampler.stop()

    audit = verify_invariants(initial_total_balance=init_bal, mode="withdrawal")
    wallet_1_balance = get_wallet_balance(1)

    return _summarize_results(
        results=results,
        total_sec=total_sec,
        telemetry=telemetry,
        warmup_ms=warmup_ms,
        audit=audit,
        extra={
            "suite": "A_HOT_ROW",
            "model": model,
            "initial_balance": str(init_bal),
            "debit_amount": str(amt),
            "final_wallet_1_balance": str(wallet_1_balance) if wallet_1_balance is not None else "0.00",
            "env_mode": cfg["env_mode"],
            "max_workers": cfg["max_workers"],
        },
    )


def run_distributed_suite(
    model: str,
    num_wallets: int = 500,
    num_requests: int = 240,
    debit_amount: Decimal = Decimal("10.00"),
    initial_balance: Decimal = Decimal("500.00"),
) -> dict[str, Any]:
    """Suite B: Distributed contention across 500 distinct-page wallets."""
    if model not in WITHDRAWAL_MODELS:
        raise ValueError(f"Unknown model: {model}")

    cfg = get_runtime_config()
    amt = _quantize(debit_amount)
    init_bal = _quantize(initial_balance)
    reset_info = reset_state(num_wallets=num_wallets, initial_balance=init_bal)
    init_total = Decimal(reset_info["initial_total_balance"])
    warmup_ms = warmup_db()

    rng = random.Random(42)
    fn = WITHDRAWAL_MODELS[model]
    assignments = [
        (rng.randint(1, num_wallets), uuid.uuid4())
        for _ in range(num_requests)
    ]
    jobs = [
        (lambda wid=w_id, k=key: fn(wid, amt, k))
        for w_id, key in assignments
    ]

    sampler = LockWaitSampler(interval_sec=0.05)
    sampler.start()
    try:
        results, total_sec = _execute_barrier_waves(jobs, cfg["max_workers"])
    finally:
        telemetry = sampler.stop()

    audit = verify_invariants(initial_total_balance=init_total, mode="withdrawal")

    return _summarize_results(
        results=results,
        total_sec=total_sec,
        telemetry=telemetry,
        warmup_ms=warmup_ms,
        audit=audit,
        extra={
            "suite": "B_DISTRIBUTED",
            "model": model,
            "num_wallets": num_wallets,
            "initial_balance_per_wallet": str(init_bal),
            "debit_amount": str(amt),
            "env_mode": cfg["env_mode"],
            "max_workers": cfg["max_workers"],
        },
    )


def run_deadlock_suite(
    mode: str,
    num_transfers: int = 60,
    transfer_amount: Decimal = Decimal("10.00"),
    initial_balance: Decimal = Decimal("1000.00"),
) -> dict[str, Any]:
    """Suite C: Bidirectional 1->2 and 2->1 transfers proving deadlock vs ordered lock safety."""
    if mode not in ("unordered", "ordered"):
        raise ValueError("mode must be 'unordered' or 'ordered'")

    cfg = get_runtime_config()
    amt = _quantize(transfer_amount)
    init_bal = _quantize(initial_balance)
    reset_info = reset_state(num_wallets=2, initial_balance=init_bal)
    init_total = Decimal(reset_info["initial_total_balance"])
    warmup_ms = warmup_db()

    fn = transfer_unordered if mode == "unordered" else transfer_ordered
    jobs: list[Callable[[], TxnResult]] = []
    for i in range(num_transfers):
        src, dst = (1, 2) if i % 2 == 0 else (2, 1)
        key = uuid.uuid4()
        jobs.append(lambda s=src, d=dst, k=key: fn(s, d, amt, k))

    sampler = LockWaitSampler(interval_sec=0.05)
    sampler.start()
    try:
        results, total_sec = _execute_barrier_waves(jobs, cfg["max_workers"])
    finally:
        telemetry = sampler.stop()

    audit = verify_invariants(initial_total_balance=init_total, mode="transfer")
    w1_bal = get_wallet_balance(1) or Decimal("0.00")
    w2_bal = get_wallet_balance(2) or Decimal("0.00")
    total_conserved = _quantize(w1_bal + w2_bal)

    return _summarize_results(
        results=results,
        total_sec=total_sec,
        telemetry=telemetry,
        warmup_ms=warmup_ms,
        audit=audit,
        extra={
            "suite": "C_DEADLOCK_ARENA",
            "mode": mode,
            "transfer_amount": str(amt),
            "wallet_1_balance": str(w1_bal),
            "wallet_2_balance": str(w2_bal),
            "total_balance": str(total_conserved),
            "deadlocks_detected": sum(
                1 for r in results if r.status == TxnStatus.DEADLOCK_ABORTED
            ),
            "env_mode": cfg["env_mode"],
            "max_workers": cfg["max_workers"],
        },
    )


def run_idempotency_suite(
    num_replays: int = 20,
    debit_amount: Decimal = Decimal("100.00"),
    initial_balance: Decimal = Decimal("1000.00"),
    model: str = "atomic_cte",
) -> dict[str, Any]:
    """Suite D: Fire num_replays concurrent requests with the exact same idempotency_key."""
    if model not in ("pessimistic", "optimistic", "atomic_cte"):
        raise ValueError("model must be 'pessimistic', 'optimistic', or 'atomic_cte'")

    cfg = get_runtime_config()
    amt = _quantize(debit_amount)
    init_bal = _quantize(initial_balance)
    reset_state(num_wallets=1, initial_balance=init_bal)
    warmup_ms = warmup_db()

    shared_key = uuid.uuid4()
    fn = WITHDRAWAL_MODELS[model]
    jobs = [(lambda: fn(1, amt, shared_key)) for _ in range(num_replays)]

    sampler = LockWaitSampler(interval_sec=0.05)
    sampler.start()
    try:
        results, total_sec = _execute_barrier_waves(jobs, min(cfg["max_workers"], num_replays))
    finally:
        telemetry = sampler.stop()

    audit = verify_invariants(initial_total_balance=init_bal, mode="withdrawal")
    final_bal = get_wallet_balance(1) or Decimal("0.00")

    return _summarize_results(
        results=results,
        total_sec=total_sec,
        telemetry=telemetry,
        warmup_ms=warmup_ms,
        audit=audit,
        extra={
            "suite": "D_IDEMPOTENCY_GUARD",
            "model": model,
            "idempotency_key": str(shared_key),
            "debit_amount": str(amt),
            "initial_balance": str(init_bal),
            "final_wallet_1_balance": str(final_bal),
            "expected_final_balance": str(_quantize(init_bal - amt)),
            "env_mode": cfg["env_mode"],
        },
    )


def fetch_audit_logs(limit: int = 50) -> list[dict[str, Any]]:
    """Fetch recent Audit_Ledger rows joined with Transactions on db_xact_id."""
    bounded_limit = max(1, min(limit, 200))
    with get_pool().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    a.audit_id,
                    a.db_xact_id::TEXT,
                    a.wallet_id,
                    a.old_balance,
                    a.new_balance,
                    a.delta,
                    a.logged_at,
                    t.txn_id,
                    t.idempotency_key::TEXT,
                    t.txn_type,
                    t.concurrency_mode,
                    t.amount
                FROM Audit_Ledger a
                LEFT JOIN Transactions t
                  ON a.db_xact_id = t.db_xact_id
                ORDER BY a.audit_id DESC
                LIMIT %s;
                """,
                (bounded_limit,),
            )
            rows = cur.fetchall()
        conn.commit()

    logs: list[dict[str, Any]] = []
    for r in rows:
        logs.append(
            {
                "audit_id": int(r[0]),
                "db_xact_id": r[1],
                "wallet_id": int(r[2]),
                "old_balance": str(_quantize(Decimal(r[3]))),
                "new_balance": str(_quantize(Decimal(r[4]))),
                "delta": str(_quantize(Decimal(r[5]))),
                "logged_at": r[6].isoformat() if r[6] is not None else None,
                "txn_id": int(r[7]) if r[7] is not None else None,
                "idempotency_key": r[8],
                "txn_type": r[9],
                "concurrency_mode": r[10],
                "amount": str(_quantize(Decimal(r[11]))) if r[11] is not None else None,
            }
        )
    return logs


def get_system_status() -> dict[str, Any]:
    """Ping PostgreSQL, measure latency, and return runtime + Wallet #1 status."""
    cfg = get_runtime_config()
    try:
        ping_ms = warmup_db()
        wallet_1 = get_wallet_balance(1)
        total_bal = get_total_balance()
        return {
            "status": "ok",
            "db_connected": True,
            "db_ping_ms": ping_ms,
            "wallet_1_balance": str(wallet_1) if wallet_1 is not None else None,
            "total_balance": str(total_bal),
            **cfg,
        }
    except Exception as exc:
        return {
            "status": "degraded",
            "db_connected": False,
            "db_ping_ms": None,
            "wallet_1_balance": None,
            "total_balance": None,
            "error": str(exc),
            **cfg,
        }
