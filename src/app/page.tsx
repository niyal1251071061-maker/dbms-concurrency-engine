"use client";

import { Flame, Layers, ShieldCheck, Terminal } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { DeadlockArenaTab } from "@/components/DeadlockArenaTab";
import { DistributedTab } from "@/components/DistributedTab";
import { HotRowLabTab } from "@/components/HotRowLabTab";
import { IdempotencyAuditExplainTab } from "@/components/IdempotencyAuditExplainTab";
import { TopStatusHeader } from "@/components/TopStatusHeader";
import type { SystemHealth } from "@/components/types";

type TabId = "hot-row" | "distributed" | "deadlock" | "audit";

const TABS: { id: TabId; label: string; icon: typeof Flame }[] = [
  { id: "hot-row", label: "1. Hot-Row Concurrency Lab", icon: Flame },
  { id: "distributed", label: "2. Distributed (500 Wallets)", icon: Layers },
  { id: "deadlock", label: "3. Live Deadlock Arena", icon: ShieldCheck },
  { id: "audit", label: "4. Idempotency, Audit & EXPLAIN", icon: Terminal },
];

export default function HomePage() {
  const [activeTab, setActiveTab] = useState<TabId>("hot-row");
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [loadingHealth, setLoadingHealth] = useState(false);
  const [resetting, setResetting] = useState(false);

  const fetchHealth = useCallback(async () => {
    setLoadingHealth(true);
    try {
      const res = await fetch("/api/health", { cache: "no-store" });
      const data = await res.json();
      setHealth(data);
    } catch (err) {
      setHealth({
        status: "offline",
        db_connected: false,
        db_ping_ms: null,
        wallet_1_balance: null,
        total_balance: null,
        env_mode: "cloud",
        env_label: "API OFFLINE",
        min_size: 1,
        max_size: 20,
        max_workers: 20,
        database_configured: false,
        is_neon: false,
        pooler_warning: false,
        hostname: "",
        error: err instanceof Error ? err.message : "Failed to reach /api/health",
      });
    } finally {
      setLoadingHealth(false);
    }
  }, []);

  useEffect(() => {
    void fetchHealth();
  }, [fetchHealth]);

  async function handleResetLedger() {
    setResetting(true);
    try {
      const res = await fetch("/api/reset", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          num_wallets: 1,
          initial_balance: "1000.00",
          apply_schema: false,
        }),
      });
      if (res.ok) {
        const data = await res.json();
        if (data.status) setHealth(data.status);
        else await fetchHealth();
      }
    } finally {
      setResetting(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#060911] text-slate-100">
      <TopStatusHeader
        health={health}
        loading={loadingHealth}
        resetting={resetting}
        onRefresh={() => void fetchHealth()}
        onResetLedger={() => void handleResetLedger()}
      />

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
        <nav className="mb-6 flex flex-wrap gap-2 border-b border-slate-800 pb-3">
          {TABS.map((tab) => {
            const Icon = tab.icon;
            const selected = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
                  selected
                    ? "border border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                    : "border border-slate-800 bg-[#0b1120] text-slate-400 hover:border-slate-700 hover:text-slate-200"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {tab.label}
              </button>
            );
          })}
        </nav>

        {activeTab === "hot-row" && (
          <HotRowLabTab
            envMode={health?.env_mode ?? "cloud"}
            onStatusSync={() => void fetchHealth()}
          />
        )}
        {activeTab === "distributed" && (
          <DistributedTab
            envMode={health?.env_mode ?? "cloud"}
            onStatusSync={() => void fetchHealth()}
          />
        )}
        {activeTab === "deadlock" && (
          <DeadlockArenaTab
            envMode={health?.env_mode ?? "cloud"}
            onStatusSync={() => void fetchHealth()}
          />
        )}
        {activeTab === "audit" && (
          <IdempotencyAuditExplainTab onStatusSync={() => void fetchHealth()} />
        )}
      </main>
    </div>
  );
}
