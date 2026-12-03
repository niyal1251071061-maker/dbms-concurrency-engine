"use client";

import { FileSearch, RefreshCw, Shield, Terminal } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { InvariantAuditorPanel } from "./InvariantAuditorPanel";
import type { AuditLogRow, ExplainResponse, SuiteRunResponse } from "./types";

interface IdempotencyAuditExplainTabProps {
  onStatusSync: () => void;
}

export function IdempotencyAuditExplainTab({ onStatusSync }: IdempotencyAuditExplainTabProps) {
  const [idemResult, setIdemResult] = useState<SuiteRunResponse | null>(null);
  const [logs, setLogs] = useState<AuditLogRow[]>([]);
  const [explain, setExplain] = useState<ExplainResponse | null>(null);
  const [runningReplay, setRunningReplay] = useState(false);
  const [loadingLogs, setLoadingLogs] = useState(false);
  const [loadingExplain, setLoadingExplain] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadAuditLogs = useCallback(async () => {
    setLoadingLogs(true);
    try {
      const res = await fetch("/api/audit-logs?limit=30");
      const data = await res.json();
      if (res.ok) setLogs(data.logs ?? []);
    } catch {
      // Ignore transient load error
    } finally {
      setLoadingLogs(false);
    }
  }, []);

  const loadExplain = useCallback(async () => {
    setLoadingExplain(true);
    try {
      const res = await fetch("/api/explain");
      const data = await res.json();
      if (res.ok) setExplain(data);
    } catch {
      // Ignore transient load error
    } finally {
      setLoadingExplain(false);
    }
  }, []);

  useEffect(() => {
    void loadAuditLogs();
    void loadExplain();
  }, [loadAuditLogs, loadExplain]);

  async function fireDuplicateReplay() {
    setError(null);
    setRunningReplay(true);
    try {
      const res = await fetch("/api/run/idempotency", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model: "atomic_cte",
          num_replays: 20,
          debit_amount: "100.00",
          initial_balance: "1000.00",
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Idempotency replay failed");
      setIdemResult(data);
      onStatusSync();
      await loadAuditLogs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unknown error");
    } finally {
      setRunningReplay(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-5">
        <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
          <div>
            <h2 className="text-base font-semibold text-slate-100">
              Suite D — Idempotency Replay Guard (20x Duplicate Request Storm)
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              Fires 20 concurrent ₹100.00 debits carrying the exact same{" "}
              <code className="font-mono text-slate-300">idempotency_key</code> UUID. Only 1 commits;
              19 are blocked cleanly with <code className="font-mono text-slate-300">DUPLICATE_IDEMPOTENT</code>.
            </p>
          </div>
          <button
            type="button"
            disabled={runningReplay}
            onClick={fireDuplicateReplay}
            className="inline-flex items-center gap-1.5 rounded-md bg-indigo-500 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-indigo-400 disabled:opacity-50"
          >
            <Shield className="h-3.5 w-3.5" />
            {runningReplay ? "Firing 20x Storm..." : "Fire 20x Duplicate Payment Replay"}
          </button>
        </div>

        {error && (
          <div className="mt-3 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
            {error}
          </div>
        )}

        {idemResult && (
          <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
            <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3.5">
              <div className="text-xs text-emerald-300">Committed Debits</div>
              <div className="mt-1 font-mono text-2xl font-bold text-emerald-200">
                {idemResult.status_counts.COMMITTED}
              </div>
            </div>
            <div className="rounded-lg border border-indigo-500/30 bg-indigo-500/10 p-3.5">
              <div className="text-xs text-indigo-300">Blocked Duplicates</div>
              <div className="mt-1 font-mono text-2xl font-bold text-indigo-200">
                {idemResult.status_counts.DUPLICATE_IDEMPOTENT}
              </div>
            </div>
            <div className="rounded-lg border border-slate-700 bg-slate-900 p-3.5">
              <div className="text-xs text-slate-400">Final Balance (from ₹1,000)</div>
              <div className="mt-1 font-mono text-2xl font-bold text-slate-100">
                ₹{idemResult.final_wallet_1_balance}
              </div>
            </div>
            <div className="rounded-lg border border-slate-700 bg-slate-900 p-3.5">
              <div className="text-xs text-slate-400">Shared Idempotency UUID</div>
              <div className="mt-1 truncate font-mono text-xs text-slate-300">
                {idemResult.idempotency_key}
              </div>
            </div>
          </div>
        )}
      </div>

      {idemResult && (
        <InvariantAuditorPanel
          audit={idemResult.audit}
          title="Idempotency Replay ACID Invariant Auditor"
        />
      )}

      {/* Live Audit Ledger Table */}
      <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-5">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <FileSearch className="h-4 w-4 text-emerald-400" />
            <h3 className="text-sm font-semibold text-slate-100">
              Live Audit_Ledger ⋈ Transactions (Joined on <code className="font-mono">db_xact_id</code>)
            </h3>
          </div>
          <button
            type="button"
            onClick={() => void loadAuditLogs()}
            disabled={loadingLogs}
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-800"
          >
            <RefreshCw className={`h-3 w-3 ${loadingLogs ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left font-mono text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-slate-400">
                <th className="py-2 pr-3">Audit ID</th>
                <th className="py-2 pr-3">db_xact_id (XID8)</th>
                <th className="py-2 pr-3">Wallet</th>
                <th className="py-2 pr-3">Old → New</th>
                <th className="py-2 pr-3">Delta</th>
                <th className="py-2 pr-3">Mode</th>
                <th className="py-2">Idempotency Key</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {logs.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-4 text-center text-slate-500">
                    No audit rows yet. Run any suite to see PL/pgSQL trigger entries.
                  </td>
                </tr>
              ) : (
                logs.map((row) => (
                  <tr key={row.audit_id} className="text-slate-300 hover:bg-slate-900/50">
                    <td className="py-2 pr-3 text-slate-400">#{row.audit_id}</td>
                    <td className="py-2 pr-3 text-cyan-300">{row.db_xact_id}</td>
                    <td className="py-2 pr-3">W{row.wallet_id}</td>
                    <td className="py-2 pr-3">
                      ₹{row.old_balance} → ₹{row.new_balance}
                    </td>
                    <td
                      className={`py-2 pr-3 font-semibold ${
                        row.delta.startsWith("-") ? "text-rose-400" : "text-emerald-400"
                      }`}
                    >
                      {row.delta}
                    </td>
                    <td className="py-2 pr-3 text-amber-300">{row.concurrency_mode ?? "-"}</td>
                    <td className="max-w-[180px] truncate py-2 text-slate-400">
                      {row.idempotency_key ?? "-"}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Live EXPLAIN (ANALYZE, BUFFERS) Viewer */}
      <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-5">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Terminal className="h-4 w-4 text-cyan-400" />
            <h3 className="text-sm font-semibold text-slate-100">
              Live PostgreSQL EXPLAIN (ANALYZE, BUFFERS)
            </h3>
          </div>
          <button
            type="button"
            onClick={() => void loadExplain()}
            disabled={loadingExplain}
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-800"
          >
            <RefreshCw className={`h-3 w-3 ${loadingExplain ? "animate-spin" : ""}`} />
            Re-capture Plans
          </button>
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div>
            <div className="mb-1.5 text-xs font-semibold text-blue-300">
              Pessimistic (SELECT ... FOR UPDATE)
            </div>
            <pre className="max-h-72 overflow-auto rounded-lg border border-slate-800 bg-[#05080f] p-3 font-mono text-[11px] leading-relaxed text-slate-300">
              {explain?.pessimistic_for_update.plan ?? "Loading query plan..."}
            </pre>
          </div>
          <div>
            <div className="mb-1.5 text-xs font-semibold text-emerald-300">
              Atomic CTE (Single-Statement UPDATE + INSERT)
            </div>
            <pre className="max-h-72 overflow-auto rounded-lg border border-slate-800 bg-[#05080f] p-3 font-mono text-[11px] leading-relaxed text-slate-300">
              {explain?.atomic_cte.plan ?? "Loading query plan..."}
            </pre>
          </div>
        </div>
      </div>
    </div>
  );
}
