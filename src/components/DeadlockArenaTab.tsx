"use client";

import { ArrowLeftRight, Flame, Lock } from "lucide-react";
import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { InvariantAuditorPanel } from "./InvariantAuditorPanel";
import type { SuiteRunResponse } from "./types";

interface DeadlockArenaTabProps {
  envMode: "cloud" | "local";
  onStatusSync: () => void;
}

export function DeadlockArenaTab({ envMode, onStatusSync }: DeadlockArenaTabProps) {
  const [unordered, setUnordered] = useState<SuiteRunResponse | null>(null);
  const [ordered, setOrdered] = useState<SuiteRunResponse | null>(null);
  const [active, setActive] = useState<SuiteRunResponse | null>(null);
  const [running, setRunning] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const numTransfers = envMode === "cloud" ? 40 : 60;

  async function runDeadlock(mode: "unordered" | "ordered") {
    setError(null);
    setRunning(mode);
    try {
      const res = await fetch("/api/run/deadlock", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mode,
          num_transfers: numTransfers,
          transfer_amount: "10.00",
          initial_balance: "1000.00",
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Deadlock test failed");
      if (mode === "unordered") setUnordered(data);
      else setOrdered(data);
      setActive(data);
      onStatusSync();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unknown error");
    } finally {
      setRunning(null);
    }
  }

  const chartData = [
    {
      name: "UNORDERED",
      committed: unordered?.status_counts.COMMITTED ?? 0,
      deadlocks: unordered?.deadlocks_detected ?? 0,
    },
    {
      name: "ORDERED",
      committed: ordered?.status_counts.COMMITTED ?? 0,
      deadlocks: ordered?.deadlocks_detected ?? 0,
    },
  ];

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-5">
        <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
          <div>
            <h2 className="text-base font-semibold text-slate-100">
              Suite C — Live Deadlock Arena (Bidirectional 1⇄2 Transfers)
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              2 wallets seeded at ₹1,000.00 each (₹2,000.00 total). Fires {numTransfers} simultaneous
              opposing transfers: <code className="font-mono text-slate-300">from → to</code> locking
              vs. canonical <code className="font-mono text-slate-300">min(id) → max(id)</code>{" "}
              locking.
            </p>
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={running !== null}
              onClick={() => runDeadlock("unordered")}
              className="inline-flex items-center gap-1.5 rounded-md border border-rose-500/40 bg-rose-500/15 px-3.5 py-2 text-xs font-semibold text-rose-200 transition hover:bg-rose-500/25 disabled:opacity-50"
            >
              <Flame className="h-3.5 w-3.5" />
              {running === "unordered" ? "Running Unordered..." : "Run Unordered (40P01)"}
            </button>
            <button
              type="button"
              disabled={running !== null}
              onClick={() => runDeadlock("ordered")}
              className="inline-flex items-center gap-1.5 rounded-md border border-emerald-500/40 bg-emerald-500/15 px-3.5 py-2 text-xs font-semibold text-emerald-200 transition hover:bg-emerald-500/25 disabled:opacity-50"
            >
              <Lock className="h-3.5 w-3.5" />
              {running === "ordered" ? "Running Ordered..." : "Run Ordered (0 Deadlocks)"}
            </button>
          </div>
        </div>

        {error && (
          <div className="mt-3 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
            {error}
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-rose-300">Unordered Locking Results</h3>
            <ArrowLeftRight className="h-4 w-4 text-rose-400" />
          </div>
          {unordered ? (
            <dl className="mt-4 grid grid-cols-2 gap-3 font-mono text-xs">
              <div className="rounded-lg bg-slate-900/90 p-3">
                <dt className="text-slate-400">40P01 Deadlocks</dt>
                <dd className="mt-1 text-xl font-bold text-rose-400">
                  {unordered.deadlocks_detected}
                </dd>
              </div>
              <div className="rounded-lg bg-slate-900/90 p-3">
                <dt className="text-slate-400">Committed</dt>
                <dd className="mt-1 text-xl font-bold text-slate-100">
                  {unordered.status_counts.COMMITTED}
                </dd>
              </div>
              <div className="rounded-lg bg-slate-900/90 p-3">
                <dt className="text-slate-400">W1 / W2 Balance</dt>
                <dd className="mt-1 text-slate-200">
                  ₹{unordered.wallet_1_balance} / ₹{unordered.wallet_2_balance}
                </dd>
              </div>
              <div className="rounded-lg bg-slate-900/90 p-3">
                <dt className="text-slate-400">Total Conserved</dt>
                <dd className="mt-1 font-bold text-emerald-300">₹{unordered.total_balance}</dd>
              </div>
            </dl>
          ) : (
            <p className="mt-4 text-xs text-slate-500">Click &quot;Run Unordered (40P01)&quot; to trigger live deadlocks.</p>
          )}
        </div>

        <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-emerald-300">Canonical Ordered Locking Results</h3>
            <Lock className="h-4 w-4 text-emerald-400" />
          </div>
          {ordered ? (
            <dl className="mt-4 grid grid-cols-2 gap-3 font-mono text-xs">
              <div className="rounded-lg bg-slate-900/90 p-3">
                <dt className="text-slate-400">40P01 Deadlocks</dt>
                <dd className="mt-1 text-xl font-bold text-emerald-400">
                  {ordered.deadlocks_detected}
                </dd>
              </div>
              <div className="rounded-lg bg-slate-900/90 p-3">
                <dt className="text-slate-400">Committed</dt>
                <dd className="mt-1 text-xl font-bold text-slate-100">
                  {ordered.status_counts.COMMITTED}
                </dd>
              </div>
              <div className="rounded-lg bg-slate-900/90 p-3">
                <dt className="text-slate-400">W1 / W2 Balance</dt>
                <dd className="mt-1 text-slate-200">
                  ₹{ordered.wallet_1_balance} / ₹{ordered.wallet_2_balance}
                </dd>
              </div>
              <div className="rounded-lg bg-slate-900/90 p-3">
                <dt className="text-slate-400">Total Conserved</dt>
                <dd className="mt-1 font-bold text-emerald-300">₹{ordered.total_balance}</dd>
              </div>
            </dl>
          ) : (
            <p className="mt-4 text-xs text-slate-500">Click &quot;Run Ordered (0 Deadlocks)&quot; to prove deadlock-free execution.</p>
          )}
        </div>
      </div>

      <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-4">
        <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
          Committed Transfers vs. PostgreSQL 40P01 Deadlocks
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
              <Legend />
              <Bar dataKey="committed" name="Committed" fill="#10b981" radius={[4, 4, 0, 0]} />
              <Bar dataKey="deadlocks" name="40P01 Deadlocks" fill="#ef4444" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      <InvariantAuditorPanel
        audit={active?.audit ?? null}
        title="Transfer Conservation & Audit Completeness"
      />
    </div>
  );
}
