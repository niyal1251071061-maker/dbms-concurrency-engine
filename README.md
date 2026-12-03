# High-Concurrency Financial Ledger Engine (V2)

A production-grade DBMS engineering project built as a single-repo **Next.js (App Router + Tailwind CSS + Recharts) + FastAPI** application deployable directly to **Vercel**, backed by **Neon Serverless PostgreSQL (Direct Connection)** with a **local Docker PostgreSQL 16** fallback for zero-jitter Local-vs-Cloud benchmarking.

## Key Engineering Highlights
- **Psycopg v3 + ConnectionPool (`backend/db.py`):** Uses `prepare_threshold=None`, exact `decimal.Decimal` monetary math (zero `float` casts on currency), automatic Neon wake-up (`warmup_db()`), and auto-tuned pool/worker limits (`ENV_MODE=cloud` -> `max_size=20`, `ENV_MODE=local` -> `max_size=40`).
- **Neon Direct Enforcement:** Rejects/warns on `-pooler` (PgBouncer transaction mode) hostnames so `SERIALIZABLE` session isolation levels and `pg_stat_activity` lock-wait monitoring work reliably.
- **Split PL/pgSQL Triggers (`schema.sql`):** `BEFORE UPDATE` maintains `updated_at`, while `AFTER UPDATE WHEN (OLD.balance_inr IS DISTINCT FROM NEW.balance_inr)` writes immutable balance deltas with `pg_current_xact_id()` into `Audit_Ledger`.
- **4 Concurrency Models (`backend/engine.py`):**
  1. `baseline`: `READ COMMITTED` unprotected read-modify-write (naturally reproduces Lost Updates under `threading.Barrier`).
  2. `pessimistic`: `READ COMMITTED` + `SELECT ... FOR UPDATE`.
  3. `optimistic`: `IsolationLevel.SERIALIZABLE` (SSI) without `FOR UPDATE`, up to 12 full-jitter exponential backoff retries (`RETRY_EXHAUSTED` tracked separately from ACID integrity).
  4. `atomic_cte`: Single-statement PostgreSQL CTE checking `balance_inr >= amount` and `ON CONFLICT (idempotency_key) DO NOTHING` atomically.
- **Deadlock Arena & Idempotency Guard:** Demonstrates live PostgreSQL `40P01` deadlocks under unordered bidirectional transfers vs. `0` deadlocks under canonical `min(id)/max(id)` lock ordering, plus 20x concurrent duplicate `idempotency_key` replay protection.
- **4-Point Automated ACID Invariant Auditor:** Verifies Balance Conservation, Audit Completeness, Delta Reconciliation, and Zero Orphan Writes after every run.

---

## 1. Neon PostgreSQL (Direct Connection) Setup
1. Create a free Neon project at [neon.tech](https://neon.tech).
2. In **Connection Details**, choose the **Direct connection** string (do **NOT** use the `-pooler` endpoint).
3. Copy `.env.example` to `.env` and set:
   ```env
   DATABASE_URL=postgresql://user:pass@ep-xxxx.region.aws.neon.tech/neondb?sslmode=require
   ENV_MODE=cloud
   ```

## 2. Local Docker PostgreSQL Setup (Zero-Jitter Fallback)
Start PostgreSQL 16 with `pg_stat_statements` enabled:
```bash
docker-compose up -d
```
Configure `.env` for local mode:
```env
DATABASE_URL=postgresql://ledger:ledger_pass@127.0.0.1:5432/ledger_db
ENV_MODE=local
```

## 3. Local Setup & Verification
```bash
# Python environment
python -m venv .venv
# Windows: .venv\Scripts\activate | macOS/Linux: source .venv/bin/activate
pip install -r requirements-bench.txt

# Apply schema.sql
python -c "from backend.db import init_schema; init_schema()"

# Run pytest concurrency & invariant suite
pytest tests/test_engine.py -v

# Run full benchmark (generates benchmark_results.png & explain_plans.txt)
python benchmark.py

# Frontend dependencies & build
npm install
npm run build
```

## 4. Running Locally (Frontend + FastAPI)
Run FastAPI in terminal 1 and Next.js in terminal 2 (Next.js automatically proxies `/api/*` to `http://127.0.0.1:8000/api/*` in development):
```bash
# Terminal 1
uvicorn api.index:app --reload --port 8000

# Terminal 2
npm run dev
```
Open `http://localhost:3000`.

## 5. Local-vs-Neon Benchmarking
1. Run `python benchmark.py` with `ENV_MODE=local` and local Docker `DATABASE_URL`; archive `benchmark_results.png` & `explain_plans.txt`.
2. Switch `.env` to your Neon Direct `DATABASE_URL` and `ENV_MODE=cloud`, then re-run `python benchmark.py` to compare network RTT, lock-wait amplification, and SSI retry behavior between local and serverless PostgreSQL.

## 6. One-Command Vercel Deployment
1. Install Vercel CLI (`npm i -g vercel`) and set environment variables in Vercel Project Settings (or via CLI):
   - `DATABASE_URL_UNPOOLED` (or `DATABASE_URL`): your Neon Direct connection string (`?sslmode=require`, **no `-pooler`**)
   - `ENV_MODE`: `cloud`
2. Co-locate Serverless Functions with Neon (`ap-southeast-1` Singapore):
   - `vercel.json` sets `"regions": ["sin1"]` and `"maxDuration": 60` for `api/index.py`.
   - In the Vercel Dashboard, also confirm **Project Settings -> Functions -> Function Region** is set to **Singapore (`sin1`)** to minimize RTT to Neon `ap-southeast-1` and prevent 504 timeouts.
   - Cloud mode automatically tunes defaults (`Hot-Row`: 60 requests / ₹300, `Distributed`: 100 requests across 500 distinct-page wallets, `Deadlock`: 40 transfers) so every UI run completes well under 25s.
3. Deploy from the repo root:
   ```bash
   vercel --prod
   ```
`vercel.json` automatically routes `/api/(.*)` to `api/index.py` with `maxDuration: 60` while Next.js serves the App Router frontend.
