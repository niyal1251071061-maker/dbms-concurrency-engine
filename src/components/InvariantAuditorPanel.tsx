"use client";

import { CheckCircle2, ShieldAlert, ShieldCheck, XCircle } from "lucide-react";
import type { AuditSummary } from "./types";

interface InvariantAuditorPanelProps {
  audit: AuditSummary | null;
  title?: string;
}

export function InvariantAuditorPanel({
  audit,
  title = "4-Point ACID Invariant Auditor",
}: InvariantAuditorPanelProps) {
  if (!audit) {
    return (
      <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-5 text-sm text-slate-400">
        Run a concurrency test to inspect mathematical ACID invariant proofs.
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-slate-800 bg-[#0b1120] p-5">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          {audit.all_passed ? (
            <ShieldCheck className="h-5 w-5 text-emerald-400" />
          ) : (
            <ShieldAlert className="h-5 w-5 text-rose-400" />
          )}
          <h3 className="text-sm font-semibold text-slate-100">{title}</h3>
        </div>
        <span
          className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
            audit.all_passed
              ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
              : "border-rose-500/40 bg-rose-500/10 text-rose-300"
          }`}
        >
          {audit.all_passed ? "4 / 4 INVARIANTS PASSED" : "ACID INTEGRITY VIOLATION"}
        </span>
      </div>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {audit.invariants.map((inv) => (
          <div
            key={inv.id}
            className={`rounded-lg border p-3.5 ${
              inv.passed
                ? "border-emerald-500/25 bg-emerald-500/5"
                : "border-rose-500/35 bg-rose-500/10"
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-slate-200">
                #{inv.id} {inv.name}
              </span>
              {inv.passed ? (
                <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-400">
                  <CheckCircle2 className="h-4 w-4" /> PASS
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 text-xs font-semibold text-rose-400">
                  <XCircle className="h-4 w-4" /> FAIL
                </span>
              )}
            </div>
            <p className="mt-1.5 font-mono text-xs text-slate-300">{inv.detail}</p>
          </div>
        ))}
      </div>
    </div>
  );
}
