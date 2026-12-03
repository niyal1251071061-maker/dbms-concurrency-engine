"use client";

import { Activity, AlertTriangle, Database, RefreshCw, RotateCcw, Server, Wallet } from "lucide-react";
import type { SystemHealth } from "./types";

interface TopStatusHeaderProps {
  health: SystemHealth | null;
  loading: boolean;
  resetting: boolean;
  onRefresh: () => void;
  onResetLedger: () => void;
}

export function TopStatusHeader({
  health,
  loading,
  resetting,
  onRefresh,
  onResetLedger,
}: TopStatusHeaderProps) {
  const isCloud = health?.env_mode === "cloud";

  return (
    <header className="border-b border-slate-800/80 bg-[#0a0f1c]/95 backdrop-blur">
      <div className="mx-auto max-w-7xl px-4 py-4 sm:px-6 lg:px-8">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div>
            <div className="flex items-center gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-emerald-500/30 bg-emerald-500/10 text-emerald-400">
                <Database className="h-5 w-5" />
              </div>
              <div>
                <h1 className="text-lg font-bold tracking-tight text-slate-50 sm:text-xl">
                  High-Concurrency Financial Ledger Engine
                </h1>
                <p className="text-xs text-slate-400">
                  V2 Systems Control Panel · Psycopg v3 Direct · ACID Concurrency &amp; Telemetry
                </p>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <span
              className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-semibold tracking-wide ${
                isCloud
                  ? "border-cyan-500/40 bg-cyan-500/10 text-cyan-300"
                  : "border-amber-500/40 bg-amber-500/10 text-amber-300"
              }`}
            >
              <Server className="h-3.5 w-3.5" />
              {health?.env_label ?? "CONNECTING..."}
            </span>

            <span className="inline-flex items-center gap-1.5 rounded-md border border-slate-700/80 bg-slate-900/90 px-2.5 py-1 font-mono text-xs text-slate-300">
              Pool: {health ? `${health.min_size}–${health.max_size}` : "--"}
            </span>

            <span className="inline-flex items-center gap-1.5 rounded-md border border-slate-700/80 bg-slate-900/90 px-2.5 py-1 font-mono text-xs text-slate-300">
              <Activity
                className={`h-3.5 w-3.5 ${
                  health?.db_connected ? "text-emerald-400" : "text-rose-400"
                }`}
              />
              {health?.db_ping_ms !== null && health?.db_ping_ms !== undefined
                ? `${health.db_ping_ms.toFixed(1)} ms`
                : "Offline"}
            </span>

            <span className="inline-flex items-center gap-1.5 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 font-mono text-xs font-semibold text-emerald-300">
              <Wallet className="h-3.5 w-3.5" />
              W1: ₹{health?.wallet_1_balance ?? "0.00"}
            </span>

            <button
              type="button"
              onClick={onRefresh}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-800/80 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-700/80 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Ping
            </button>

            <button
              type="button"
              onClick={onResetLedger}
              disabled={resetting}
              className="inline-flex items-center gap-1.5 rounded-md border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-semibold text-rose-200 transition hover:bg-rose-500/25 disabled:opacity-50"
            >
              <RotateCcw className={`h-3.5 w-3.5 ${resetting ? "animate-spin" : ""}`} />
              {resetting ? "Resetting..." : "Reset Ledger"}
            </button>
          </div>
        </div>

        {health?.pooler_warning && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
            <AlertTriangle className="h-4 w-4 shrink-0 text-amber-400" />
            <span>
              Warning: <code className="font-mono">-pooler</code> detected in{" "}
              <code className="font-mono">DATABASE_URL</code>. Switch to Neon Direct connection so
              SERIALIZABLE isolation and <code className="font-mono">pg_stat_activity</code> stay
              accurate.
            </span>
          </div>
        )}

        {health && !health.db_connected && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
            <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400" />
            <span>Database disconnected: {health.error ?? "Check DATABASE_URL and FastAPI."}</span>
          </div>
        )}
      </div>
    </header>
  );
}
