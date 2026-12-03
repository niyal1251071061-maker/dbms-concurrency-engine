"""Pytest unit, concurrency, deadlock, idempotency, and FastAPI smoke test suite."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
import sys
import uuid

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient
import pytest

from api.index import app
from backend.db import get_pool, get_wallet_balance, init_schema, reset_state
from backend.engine import (
    TxnStatus,
    percentile,
    run_deadlock_suite,
    run_distributed_suite,
    run_hot_row_suite,
    run_idempotency_suite,
    withdraw_atomic_cte,
    withdraw_optimistic,
    withdraw_pessimistic,
)


@pytest.fixture(scope="session", autouse=True)
def _apply_database_schema() -> None:
    init_schema()


def test_schema_tables_indexes_and_split_triggers_exist() -> None:
    with get_pool().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_name IN ('users', 'wallets', 'transactions', 'audit_ledger')
                ORDER BY table_name;
                """
            )
            tables = [r[0] for r in cur.fetchall()]
            assert tables == ["audit_ledger", "transactions", "users", "wallets"]

            cur.execute(
                """
                SELECT tgname
                FROM pg_trigger
                WHERE tgrelid = 'wallets'::regclass
                  AND NOT tgisinternal
                ORDER BY tgname;
                """
            )
            triggers = [r[0] for r in cur.fetchall()]
            assert "trg_wallets_set_updated_at" in triggers
            assert "trg_wallets_log_balance_change" in triggers

            cur.execute(
                """
                SELECT indexname
                FROM pg_indexes
                WHERE schemaname = 'public'
                  AND indexname IN (
                      'idx_transactions_sender_created',
                      'idx_audit_ledger_wallet_xact'
                  )
                ORDER BY indexname;
                """
            )
            indexes = [r[0] for r in cur.fetchall()]
            assert indexes == [
                "idx_audit_ledger_wallet_xact",
                "idx_transactions_sender_created",
            ]
        conn.commit()


def test_pure_python_percentile_math() -> None:
    assert percentile([], 95.0) == 0.0
    assert percentile([10.0], 95.0) == 10.0
    assert percentile([10.0, 20.0, 30.0, 40.0], 50.0) == 25.0
    assert percentile([1.0, 2.0, 3.0, 4.0, 5.0], 95.0) == 4.8


def test_decimal_exact_single_withdrawals() -> None:
    reset_state(num_wallets=1, initial_balance=Decimal("100.05"))
    res1 = withdraw_pessimistic(1, Decimal("0.05"), uuid.uuid4())
    res2 = withdraw_optimistic(1, Decimal("10.00"), uuid.uuid4())
    res3 = withdraw_atomic_cte(1, Decimal("25.00"), uuid.uuid4())
    assert res1.status == TxnStatus.COMMITTED
    assert res2.status == TxnStatus.COMMITTED
    assert res3.status == TxnStatus.COMMITTED
    assert get_wallet_balance(1) == Decimal("65.00")


def test_hot_row_baseline_reproduces_lost_update() -> None:
    res = run_hot_row_suite(
        model="baseline",
        num_requests=80,
        debit_amount=Decimal("10.00"),
        initial_balance=Decimal("1000.00"),
    )
    assert res["audit"]["invariants"][0]["passed"] is False
    assert res["audit"]["all_passed"] is False


@pytest.mark.parametrize("model", ["pessimistic", "optimistic", "atomic_cte"])
def test_hot_row_safe_models_preserve_all_four_acid_invariants(model: str) -> None:
    res = run_hot_row_suite(
        model=model,
        num_requests=100,
        debit_amount=Decimal("10.00"),
        initial_balance=Decimal("1000.00"),
    )
    assert res["audit"]["all_passed"] is True
    for inv in res["audit"]["invariants"]:
        assert inv["passed"] is True, f"Failed {inv['name']}: {inv}"


def test_distributed_500_wallets_distinct_pages_and_invariants() -> None:
    for model in ("optimistic", "atomic_cte"):
        res = run_distributed_suite(
            model=model,
            num_wallets=500,
            num_requests=200,
            debit_amount=Decimal("10.00"),
            initial_balance=Decimal("500.00"),
        )
        assert res["audit"]["all_passed"] is True
        if model == "optimistic":
            assert (
                res["status_counts"]["COMMITTED"] + res["status_counts"]["RETRY_EXHAUSTED"]
                == 200
            )
            assert res["status_counts"]["COMMITTED"] >= 190
        else:
            assert res["status_counts"]["COMMITTED"] == 200

    with get_pool().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(DISTINCT split_part(ctid::text, ',', 1)) FROM Wallets;"
            )
            distinct_pages = int(cur.fetchone()[0])
        conn.commit()
    assert distinct_pages >= 450


def test_deadlock_arena_unordered_vs_ordered() -> None:
    unordered = run_deadlock_suite(
        mode="unordered",
        num_transfers=60,
        transfer_amount=Decimal("10.00"),
        initial_balance=Decimal("1000.00"),
    )
    assert unordered["deadlocks_detected"] > 0
    assert unordered["total_balance"] == "2000.00"
    assert unordered["audit"]["all_passed"] is True

    ordered = run_deadlock_suite(
        mode="ordered",
        num_transfers=60,
        transfer_amount=Decimal("10.00"),
        initial_balance=Decimal("1000.00"),
    )
    assert ordered["deadlocks_detected"] == 0
    assert ordered["status_counts"]["COMMITTED"] == 60
    assert ordered["total_balance"] == "2000.00"
    assert ordered["audit"]["all_passed"] is True


def test_idempotency_20x_concurrent_replay() -> None:
    res = run_idempotency_suite(
        num_replays=20,
        debit_amount=Decimal("100.00"),
        initial_balance=Decimal("1000.00"),
        model="atomic_cte",
    )
    assert res["status_counts"]["COMMITTED"] == 1
    assert res["status_counts"]["DUPLICATE_IDEMPOTENT"] == 19
    assert res["final_wallet_1_balance"] == "900.00"
    assert res["audit"]["all_passed"] is True


def test_fastapi_endpoints_smoke() -> None:
    client = TestClient(app)
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["db_connected"] is True

    explain = client.get("/api/explain")
    assert explain.status_code == 200
    assert "pessimistic_for_update" in explain.json()
    assert "atomic_cte" in explain.json()

    logs = client.get("/api/audit-logs?limit=10")
    assert logs.status_code == 200
    assert isinstance(logs.json()["logs"], list)
