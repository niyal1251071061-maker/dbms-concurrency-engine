"use client";

import { Play, Zap } from "lucide-react";
import { useEffect, useState } from "react";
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

interface HotRowLabTabProps {
  envMode: "cloud" | "local";
  onStatusSync: () => void;
}

const MODELS = [
  { id: "baseline", label: "Baseline (RMW)", accent: "border-rose-500/40 text-rose-300 hover:bg-rose-500/15" },
  { id: "pessimistic", label: "Pessimistic (FOR UPDATE)", accent: "border-blue-500/40 text-blue-300 hover:bg-blue-500/15" },
  { id: "optimistic", label: "Optimistic (SSI)", accent: "border-amber-500/40 text-amber-300 hover:bg-amber-500/15" },
  { id: "atomic_cte", label: "Atomic CTE", accent: "border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/15" },
] as const;

export function HotRowLabTab({ envMode, onStatusSync }: HotRowLabTabProps) {
  const [results, setResults] = useState<Record<string, SuiteRunResponse>>({});
  const [activeModel, setActiveModel] = useState<string | null>(null);
  const [running, setRunning] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [numRequests, setNumRequests] = useState<number>(envMode === "cloud" ? 60 : 120);
  const initialBalance = envMode === "cloud" ? "300.00" : "1000.00";

  useEffect(() => {
    setNumRequests(envMode === "cloud" ? 60 : 120);
  }, [envMode]);

  async function runSingle(model: string) {
    setError(null);
    setRunning(model);
    try {
      const res = await fetch("/api/run/hot-row", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model,
          num_requests: numRequests,
          debit_amount: "10.00",
          initial_balance: initialBalance,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Hot-row request failed");
      setResults((prev) => ({ ...prev, [model]: data }));
      setActiveModel(model);
      onStatusSync();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unknown error");
    } finally {
      setRunning(null);
    }
  }

  async function runAllFour() {
    setError(null);
    for (const m of MODELS) {
      setRunning(m.id);
      try {
        const res = await fetch("/api/run/hot-row", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            model: m.id,
            num_requests: numRequests,
            debit_amount: "10.00",
            initial_balance: initialBalance,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || `Failed on ${m.id}`);
        setResults((prev) => ({ ...prev, [m.id]: data }));
        setActiveModel(m.id);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed running all models");
        break;
      }
    }
    setRunning(null);
    onStatusSync();
  }

  const current = activeModel ? results[activeModel] : null;
  const chartData = MODELS.map((m) => {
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
              Suite A — Single-Wallet Hot-Row Contention Lab
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              Wallet #1 seeded with ₹{initialBalance} · Concurrent ₹10.00 debits synchronized via{" "}
              <code className="font-mono text-slate-300">threading.Barrier</code> + 50 ms{" "}
              <code className="font-mono text-slate-300">pg_stat_activity</code> lock sampler.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-2 rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-300">
              Requests
              <input
                type="number"
                min={20}
                max={200}
                step={10}
                value={numRequests}
                onChange={(e) => setNumRequests(Number(e.target.value) || 120)}
                className="w-14 bg-transparent font-mono text-slate-100 outline-none"
              />
            </label>
            <button
              type="button"
              disabled={running !== null}
              onClick={runAllFour}
              className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-3.5 py-2 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-50"
            >
              <Zap className="h-3.5 w-3.5" />
              {running ? `Running ${running}...` : "Run All 4 & Compare"}
            </button>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap gap-2">
          {MODELS.map((m) => (
            <button
              key={m.id}
              type="button"
              disabled={running !== null}
              onClick={() => runSingle(m.id)}
              className={`inline-flex items-center gap-1.5 rounded-md border bg-slate-900/80 px-3 py-1.5 text-xs font-medium transition disabled:opacity-50 ${m.accent} ${
                activeModel === m.id ? "ring-1 ring-slate-400" : ""
              }`}
            >
              <Play className="h-3 w-3" />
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
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
          <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
            <div className="text-xs text-slate-400">Final Balance ({current.model})</div>
            <div className="mt-1 font-mono text-xl font-bold text-emerald-300">
              ₹{current.final_wallet_1_balance}
            </div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
            <div className="text-xs text-slate-400">Throughput</div>
            <div className="mt-1 font-mono text-xl font-bold text-slate-100">
              {current.tps.toFixed(1)} req/s
            </div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
            <div className="text-xs text-slate-400">p95 Latency</div>
            <div className="mt-1 font-mono text-xl font-bold text-cyan-300">
              {current.p95_latency_ms.toFixed(1)} ms
            </div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
            <div className="text-xs text-slate-400">Peak Lock Waits</div>
            <div className="mt-1 font-mono text-xl font-bold text-amber-300">
              {current.telemetry.peak_lock_waits}
            </div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
            <div className="text-xs text-slate-400">Status Breakdown</div>
            <div className="mt-1 font-mono text-xs text-slate-200">
              OK: {current.status_counts.COMMITTED} · Insuff:{" "}
              {current.status_counts.INSUFFICIENT_FUNDS} · RetryExh:{" "}
              {current.status_counts.RETRY_EXHAUSTED}
            </div>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
          <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
            Throughput (TPS)
          </h3>
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="name" stroke="#94a3b8" fontSize={10} />
                <YAxis stroke="#94a3b8" fontSize={11} />
                <Tooltip
                  contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", fontSize: 12 }}
                />
                <Bar dataKey="tps" fill="#10b981" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
          <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
            p95 Latency (ms)
          </h3>
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="name" stroke="#94a3b8" fontSize={10} />
                <YAxis stroke="#94a3b8" fontSize={11} />
                <Tooltip
                  contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", fontSize: 12 }}
                />
                <Bar dataKey="p95" fill="#38bdf8" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
          <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
            SSI Retries
          </h3>
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="name" stroke="#94a3b8" fontSize={10} />
                <YAxis stroke="#94a3b8" fontSize={11} />
                <Tooltip
                  contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", fontSize: 12 }}
                />
                <Bar dataKey="retries" fill="#f59e0b" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <InvariantAuditorPanel
        audit={current?.audit ?? null}
        title={
          current
            ? `4-Point ACID Invariant Auditor (${current.model?.toUpperCase()})`
            : "4-Point ACID Invariant Auditor"
        }
      />
    </div>
  );
}
