"use client";

import { Layers, Play } from "lucide-react";
import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { InvariantAuditorPanel } from "./InvariantAuditorPanel";
import type { SuiteRunResponse } from "./types";

interface DistributedTabProps {
  envMode: "cloud" | "local";
  onStatusSync: () => void;
}

const DIST_MODELS = [
  { id: "pessimistic", label: "Pessimistic (FOR UPDATE)" },
  { id: "optimistic", label: "Optimistic (SSI)" },
  { id: "atomic_cte", label: "Atomic CTE" },
] as const;

export function DistributedTab({ envMode, onStatusSync }: DistributedTabProps) {
  const [results, setResults] = useState<Record<string, SuiteRunResponse>>({});
  const [activeModel, setActiveModel] = useState<string | null>(null);
  const [running, setRunning] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const numWallets = 500;
  const numRequests = envMode === "cloud" ? 100 : 240;

  async function runModel(model: string) {
    setError(null);
    setRunning(model);
    try {
      const res = await fetch("/api/run/distributed", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model,
          num_wallets: numWallets,
          num_requests: numRequests,
          debit_amount: "10.00",
          initial_balance: "500.00",
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Distributed run failed");
      setResults((prev) => ({ ...prev, [model]: data }));
      setActiveModel(model);
      onStatusSync();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unknown error");
    } finally {
      setRunning(null);
    }
  }

  async function runComparison() {
    setError(null);
    for (const m of DIST_MODELS) {
      setRunning(m.id);
      try {
        const res = await fetch("/api/run/distributed", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            model: m.id,
            num_wallets: numWallets,
            num_requests: numRequests,
            debit_amount: "10.00",
            initial_balance: "500.00",
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || `Failed on ${m.id}`);
        setResults((prev) => ({ ...prev, [m.id]: data }));
        setActiveModel(m.id);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed comparison");
        break;
      }
    }
    setRunning(null);
    onStatusSync();
  }

  const current = activeModel ? results[activeModel] : null;
  const chartData = DIST_MODELS.map((m) => {
    const r = results[m.id];
    return {
      name: m.id.toUpperCase(),
      tps: r ? r.tps : 0,
      p95: r ? r.p95_latency_ms : 0,
      retries: r ? r.total_retries : 0,
    };
  });

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-5">
        <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
          <div>
            <h2 className="text-base font-semibold text-slate-100">
              Suite B — Distributed Contention ({numWallets} Wallets, {numRequests} Concurrent Debits)
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              {numWallets} wallets across distinct 8 KB heap pages (fillfactor=10). Proves Optimistic
              SSI scales cleanly without page-level SIREAD aborts when contention is sharded across
              rows.
            </p>
          </div>
          <button
            type="button"
            disabled={running !== null}
            onClick={runComparison}
            className="inline-flex items-center gap-1.5 rounded-md bg-cyan-500 px-3.5 py-2 text-xs font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:opacity-50"
          >
            <Layers className="h-3.5 w-3.5" />
            {running ? `Running ${running}...` : `Compare All 3 (${numWallets} Wallets)`}
          </button>
        </div>

        <div className="mt-4 flex flex-wrap gap-2">
          {DIST_MODELS.map((m) => (
            <button
              key={m.id}
              type="button"
              disabled={running !== null}
              onClick={() => runModel(m.id)}
              className={`inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-800 disabled:opacity-50 ${
                activeModel === m.id ? "ring-1 ring-cyan-400" : ""
              }`}
            >
              <Play className="h-3 w-3 text-cyan-400" />
              {m.label}
            </button>
          ))}
        </div>

        {error && (
          <div className="mt-3 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
            {error}
          </div>
        )}
      </div>

      {current && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
            <div className="text-xs text-slate-400">Throughput ({current.model})</div>
            <div className="mt-1 font-mono text-xl font-bold text-cyan-300">
              {current.tps.toFixed(1)} req/s
            </div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
            <div className="text-xs text-slate-400">p95 Latency</div>
            <div className="mt-1 font-mono text-xl font-bold text-slate-100">
              {current.p95_latency_ms.toFixed(1)} ms
            </div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
            <div className="text-xs text-slate-400">Total SSI Retries</div>
            <div className="mt-1 font-mono text-xl font-bold text-amber-300">
              {current.total_retries}
            </div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
            <div className="text-xs text-slate-400">Committed / Total</div>
            <div className="mt-1 font-mono text-xl font-bold text-emerald-300">
              {current.status_counts.COMMITTED} / {current.total_requests}
            </div>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
          <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
            Distributed TPS Comparison
          </h3>
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="name" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} />
                <Tooltip
                  contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", fontSize: 12 }}
                />
                <Bar dataKey="tps" fill="#22d3ee" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
          <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
            p95 Latency (ms) &amp; Retries
          </h3>
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="name" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} />
                <Tooltip
                  contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", fontSize: 12 }}
                />
                <Bar dataKey="p95" fill="#818cf8" radius={[4, 4, 0, 0]} />
                <Bar dataKey="retries" fill="#f59e0b" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <InvariantAuditorPanel
        audit={current?.audit ?? null}
        title="500-Wallet ACID Invariant Auditor"
      />
    </div>
  );
}
