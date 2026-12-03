export interface SystemHealth {
  status: string;
  db_connected: boolean;
  db_ping_ms: number | null;
  wallet_1_balance: string | null;
  total_balance: string | null;
  env_mode: "cloud" | "local";
  env_label: string;
  min_size: number;
  max_size: number;
  max_workers: number;
  database_configured: boolean;
  is_neon: boolean;
  pooler_warning: boolean;
  hostname: string;
  recommended_defaults?: {
    hot_row_requests: number;
    hot_row_balance: string;
    distributed_wallets: number;
    distributed_requests: number;
    deadlock_transfers: number;
  };
  error?: string;
}

export interface InvariantItem {
  id: number;
  name: string;
  passed: boolean;
  expected: string | number;
  actual: string | number;
  detail: string;
}

export interface AuditSummary {
  all_passed: boolean;
  initial_total_balance: string;
  final_total_balance: string;
  expected_total_balance: string;
  committed_debits: string;
  txn_count: number;
  audit_count: number;
  orphan_audit_count: number;
  invariants: InvariantItem[];
}

export interface TelemetrySummary {
  peak_lock_waits: number;
  avg_lock_waits: number;
  peak_ungranted_locks: number;
  peak_active_sessions: number;
  samples_collected: number;
}

export interface SuiteRunResponse {
  suite: string;
  model?: string;
  mode?: string;
  total_requests: number;
  duration_sec: number;
  warmup_ms: number;
  tps: number;
  committed_tps: number;
  p50_latency_ms: number;
  p95_latency_ms: number;
  p99_latency_ms: number;
  total_retries: number;
  status_counts: {
    COMMITTED: number;
    INSUFFICIENT_FUNDS: number;
    RETRY_EXHAUSTED: number;
    DEADLOCK_ABORTED: number;
    DUPLICATE_IDEMPOTENT: number;
  };
  telemetry: TelemetrySummary;
  audit: AuditSummary;
  initial_balance?: string;
  final_wallet_1_balance?: string;
  expected_final_balance?: string;
  wallet_1_balance?: string;
  wallet_2_balance?: string;
  total_balance?: string;
  deadlocks_detected?: number;
  idempotency_key?: string;
  num_wallets?: number;
}

export interface AuditLogRow {
  audit_id: number;
  db_xact_id: string;
  wallet_id: number;
  old_balance: string;
  new_balance: string;
  delta: string;
  logged_at: string | null;
  txn_id: number | null;
  idempotency_key: string | null;
  txn_type: string | null;
  concurrency_mode: string | null;
  amount: string | null;
}

export interface ExplainResponse {
  pessimistic_for_update: {
    query: string;
    plan: string;
    lines: string[];
  };
  atomic_cte: {
    query: string;
    plan: string;
    lines: string[];
  };
}
