"""FastAPI entrypoint for Vercel serverless functions and local uvicorn dev server."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
import sys
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.db import get_runtime_config, init_schema, reset_state  # noqa: E402
from backend.engine import (  # noqa: E402
    fetch_audit_logs,
    get_system_status,
    run_deadlock_suite,
    run_distributed_suite,
    run_hot_row_suite,
    run_idempotency_suite,
)
from backend.telemetry import run_explain_plans  # noqa: E402

app = FastAPI(
    title="High-Concurrency Financial Ledger Engine V2",
    version="2.0.0",
    description="ACID concurrency, deadlock arena, idempotency replay, and telemetry API.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ResetRequest(BaseModel):
    num_wallets: int = Field(default=1, ge=1, le=1000)
    initial_balance: Decimal = Field(default=Decimal("1000.00"), ge=Decimal("0.00"))
    apply_schema: bool = Field(default=False)


class HotRowRequest(BaseModel):
    model: Literal["baseline", "pessimistic", "optimistic", "atomic_cte"] = "pessimistic"
    num_requests: int | None = Field(default=None, ge=10, le=300)
    debit_amount: Decimal = Field(default=Decimal("10.00"), gt=Decimal("0.00"))
    initial_balance: Decimal | None = Field(default=None, ge=Decimal("0.00"))


class DistributedRequest(BaseModel):
    model: Literal["baseline", "pessimistic", "optimistic", "atomic_cte"] = "optimistic"
    num_wallets: int | None = Field(default=None, ge=5, le=1000)
    num_requests: int | None = Field(default=None, ge=20, le=500)
    debit_amount: Decimal = Field(default=Decimal("10.00"), gt=Decimal("0.00"))
    initial_balance: Decimal = Field(default=Decimal("500.00"), ge=Decimal("0.00"))


class DeadlockRequest(BaseModel):
    mode: Literal["unordered", "ordered"] = "unordered"
    num_transfers: int | None = Field(default=None, ge=10, le=200)
    transfer_amount: Decimal = Field(default=Decimal("10.00"), gt=Decimal("0.00"))
    initial_balance: Decimal = Field(default=Decimal("1000.00"), ge=Decimal("0.00"))


class IdempotencyRequest(BaseModel):
    model: Literal["pessimistic", "optimistic", "atomic_cte"] = "atomic_cte"
    num_replays: int = Field(default=20, ge=2, le=100)
    debit_amount: Decimal = Field(default=Decimal("100.00"), gt=Decimal("0.00"))
    initial_balance: Decimal = Field(default=Decimal("1000.00"), ge=Decimal("0.00"))


@app.get("/api/health")
def api_health() -> dict:
    return get_system_status()


@app.post("/api/reset")
def api_reset(payload: ResetRequest) -> dict:
    try:
        if payload.apply_schema:
            init_schema()
        summary = reset_state(
            num_wallets=payload.num_wallets,
            initial_balance=payload.initial_balance,
        )
        status = get_system_status()
        return {"reset": summary, "status": status}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/run/hot-row")
def api_run_hot_row(payload: HotRowRequest) -> dict:
    try:
        defaults = get_runtime_config()["recommended_defaults"]
        num_requests = (
            payload.num_requests
            if payload.num_requests is not None
            else int(defaults["hot_row_requests"])
        )
        initial_balance = (
            payload.initial_balance
            if payload.initial_balance is not None
            else Decimal(str(defaults["hot_row_balance"]))
        )
        return run_hot_row_suite(
            model=payload.model,
            num_requests=num_requests,
            debit_amount=payload.debit_amount,
            initial_balance=initial_balance,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/run/distributed")
def api_run_distributed(payload: DistributedRequest) -> dict:
    try:
        defaults = get_runtime_config()["recommended_defaults"]
        num_wallets = (
            payload.num_wallets
            if payload.num_wallets is not None
            else int(defaults["distributed_wallets"])
        )
        num_requests = (
            payload.num_requests
            if payload.num_requests is not None
            else int(defaults["distributed_requests"])
        )
        return run_distributed_suite(
            model=payload.model,
            num_wallets=num_wallets,
            num_requests=num_requests,
            debit_amount=payload.debit_amount,
            initial_balance=payload.initial_balance,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/run/deadlock")
def api_run_deadlock(payload: DeadlockRequest) -> dict:
    try:
        defaults = get_runtime_config()["recommended_defaults"]
        num_transfers = (
            payload.num_transfers
            if payload.num_transfers is not None
            else int(defaults["deadlock_transfers"])
        )
        return run_deadlock_suite(
            mode=payload.mode,
            num_transfers=num_transfers,
            transfer_amount=payload.transfer_amount,
            initial_balance=payload.initial_balance,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/run/idempotency")
def api_run_idempotency(payload: IdempotencyRequest) -> dict:
    try:
        return run_idempotency_suite(
            num_replays=payload.num_replays,
            debit_amount=payload.debit_amount,
            initial_balance=payload.initial_balance,
            model=payload.model,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/audit-logs")
def api_audit_logs(limit: int = Query(default=50, ge=1, le=200)) -> dict:
    try:
        return {"logs": fetch_audit_logs(limit=limit)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/explain")
def api_explain() -> dict:
    try:
        return run_explain_plans()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
