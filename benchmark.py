"""CLI benchmark runner for Suites A-D, EXPLAIN plans, and matplotlib report charts."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from backend.db import get_runtime_config, init_schema  # noqa: E402
from backend.engine import (  # noqa: E402
    run_deadlock_suite,
    run_distributed_suite,
    run_hot_row_suite,
    run_idempotency_suite,
)
from backend.telemetry import run_explain_plans  # noqa: E402

ROOT_DIR = Path(__file__).resolve().parent


def _print_table(title: str, headers: list[str], rows: list[list[str]]) -> None:
    print(f"\n=== {title} ===")
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    sep = "+-" + "-+-".join("-" * w for w in widths) + "-+"
    header_line = "| " + " | ".join(headers[i].ljust(widths[i]) for i in range(len(headers))) + " |"
    print(sep)
    print(header_line)
    print(sep)
    for row in rows:
        print("| " + " | ".join(row[i].ljust(widths[i]) for i in range(len(row))) + " |")
    print(sep)


def _save_charts(
    hot_row_results: list[dict],
    dist_results: list[dict],
    deadlock_results: list[dict],
    idem_result: dict,
    out_path: Path,
) -> None:
    plt.style.use("dark_background")
    fig, axes = plt.subplots(2, 2, figsize=(14, 9))
    fig.patch.set_facecolor("#090d16")
    for ax in axes.flat:
        ax.set_facecolor("#0f172a")
        ax.grid(axis="y", linestyle="--", alpha=0.25, color="#475569")

    # Panel 1: Suite A Hot-Row TPS vs p95 Latency
    models_a = [r["model"].upper() for r in hot_row_results]
    tps_a = [r["tps"] for r in hot_row_results]
    p95_a = [r["p95_latency_ms"] for r in hot_row_results]
    x_a = range(len(models_a))
    ax1 = axes[0, 0]
    bars1 = ax1.bar(x_a, tps_a, color=["#ef4444", "#3b82f6", "#f59e0b", "#10b981"], width=0.55)
    ax1.set_xticks(list(x_a))
    ax1.set_xticklabels(models_a, fontsize=9)
    ax1.set_ylabel("Throughput (req/s)")
    ax1.set_title("Suite A: Hot-Row Contention (1 Wallet, 120 Debits)", fontsize=11, fontweight="bold")
    for bar, p95 in zip(bars1, p95_a):
        ax1.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + max(tps_a) * 0.02,
            f"{bar.get_height():.1f} tps\np95={p95:.0f}ms",
            ha="center",
            va="bottom",
            fontsize=8,
            color="#e2e8f0",
        )

    # Panel 2: Suite B Distributed 500-Wallet TPS Comparison
    models_b = [r["model"].upper() for r in dist_results]
    tps_b = [r["tps"] for r in dist_results]
    retries_b = [r["total_retries"] for r in dist_results]
    x_b = range(len(models_b))
    ax2 = axes[0, 1]
    bars2 = ax2.bar(x_b, tps_b, color=["#3b82f6", "#f59e0b", "#10b981"], width=0.5)
    ax2.set_xticks(list(x_b))
    ax2.set_xticklabels(models_b, fontsize=9)
    ax2.set_ylabel("Throughput (req/s)")
    ax2.set_title("Suite B: Distributed Contention (500 Wallets, 240 Debits)", fontsize=11, fontweight="bold")
    for bar, ret in zip(bars2, retries_b):
        ax2.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + max(tps_b) * 0.02,
            f"{bar.get_height():.1f} tps\nretries={ret}",
            ha="center",
            va="bottom",
            fontsize=8,
            color="#e2e8f0",
        )

    # Panel 3: Suite C Deadlock Arena
    modes_c = [r["mode"].upper() for r in deadlock_results]
    deadlocks_c = [r["deadlocks_detected"] for r in deadlock_results]
    committed_c = [r["status_counts"]["COMMITTED"] for r in deadlock_results]
    x_c = list(range(len(modes_c)))
    ax3 = axes[1, 0]
    w = 0.35
    ax3.bar([i - w / 2 for i in x_c], committed_c, width=w, label="Committed", color="#10b981")
    ax3.bar([i + w / 2 for i in x_c], deadlocks_c, width=w, label="40P01 Deadlocks", color="#ef4444")
    ax3.set_xticks(x_c)
    ax3.set_xticklabels(modes_c, fontsize=9)
    ax3.set_ylabel("Transaction Count")
    ax3.set_title("Suite C: Deadlock Arena (Bidirectional Transfers)", fontsize=11, fontweight="bold")
    ax3.legend(frameon=False, fontsize=8)

    # Panel 4: Suite D Idempotency Replay Guard
    ax4 = axes[1, 1]
    committed_d = idem_result["status_counts"]["COMMITTED"]
    dup_d = idem_result["status_counts"]["DUPLICATE_IDEMPOTENT"]
    bars4 = ax4.bar(
        ["Committed Debits", "Blocked Replays"],
        [committed_d, dup_d],
        color=["#10b981", "#6366f1"],
        width=0.45,
    )
    ax4.set_ylabel("Requests (20 Total)")
    ax4.set_title(
        f"Suite D: Idempotency Replay Guard (Final Balance: INR {idem_result['final_wallet_1_balance']})",
        fontsize=11,
        fontweight="bold",
    )
    for bar in bars4:
        ax4.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + 0.4,
            f"{int(bar.get_height())}",
            ha="center",
            va="bottom",
            fontsize=10,
            fontweight="bold",
            color="#e2e8f0",
        )

    cfg = get_runtime_config()
    fig.suptitle(
        f"High-Concurrency Financial Ledger Engine V2 | Mode: {cfg['env_label']} (Workers: {cfg['max_workers']})",
        fontsize=13,
        fontweight="bold",
        color="#f8fafc",
    )
    fig.tight_layout(rect=[0, 0.02, 1, 0.95])
    fig.savefig(out_path, dpi=160)
    plt.close(fig)


def main() -> int:
    cfg = get_runtime_config()
    print(
        f"Initializing schema and running benchmark suite [{cfg['env_label']}, "
        f"pool={cfg['min_size']}..{cfg['max_size']}, max_workers={cfg['max_workers']}, "
        f"source={cfg['connection_env_var']}, direct={cfg['direct_connection']}]"
    )
    init_schema()

    # Suite A: Hot-Row Contention
    hot_row_models = ["baseline", "pessimistic", "optimistic", "atomic_cte"]
    hot_row_results = [
        run_hot_row_suite(
            model=m,
            num_requests=120,
            debit_amount=Decimal("10.00"),
            initial_balance=Decimal("1000.00"),
        )
        for m in hot_row_models
    ]
    _print_table(
        "Suite A: Hot-Row Contention (1 Wallet, INR 1000.00, 120 x INR 10.00)",
        [
            "Model",
            "TPS",
            "p50 (ms)",
            "p95 (ms)",
            "Committed",
            "Insuff/RetryExh",
            "Retries",
            "Peak Locks",
            "Final Bal",
            "4/4 ACID",
        ],
        [
            [
                r["model"],
                f"{r['tps']:.2f}",
                f"{r['p50_latency_ms']:.1f}",
                f"{r['p95_latency_ms']:.1f}",
                str(r["status_counts"]["COMMITTED"]),
                f"{r['status_counts']['INSUFFICIENT_FUNDS']}/{r['status_counts']['RETRY_EXHAUSTED']}",
                str(r["total_retries"]),
                str(r["telemetry"]["peak_lock_waits"]),
                f"INR {r['final_wallet_1_balance']}",
                "PASS" if r["audit"]["all_passed"] else "FAIL (Inv1 Lost Update)",
            ]
            for r in hot_row_results
        ],
    )

    # Suite B: Distributed Contention (500 Distinct-Page Wallets)
    dist_models = ["pessimistic", "optimistic", "atomic_cte"]
    dist_results = [
        run_distributed_suite(
            model=m,
            num_wallets=500,
            num_requests=240,
            debit_amount=Decimal("10.00"),
            initial_balance=Decimal("500.00"),
        )
        for m in dist_models
    ]
    _print_table(
        "Suite B: Distributed Contention (500 Wallets x INR 500.00, 240 x INR 10.00)",
        ["Model", "TPS", "p50 (ms)", "p95 (ms)", "Committed", "Retries", "Peak Locks", "4/4 ACID"],
        [
            [
                r["model"],
                f"{r['tps']:.2f}",
                f"{r['p50_latency_ms']:.1f}",
                f"{r['p95_latency_ms']:.1f}",
                str(r["status_counts"]["COMMITTED"]),
                str(r["total_retries"]),
                str(r["telemetry"]["peak_lock_waits"]),
                "PASS" if r["audit"]["all_passed"] else "FAIL",
            ]
            for r in dist_results
        ],
    )

    # Suite C: Live Deadlock Arena
    deadlock_results = [
        run_deadlock_suite(
            mode=m,
            num_transfers=60,
            transfer_amount=Decimal("10.00"),
            initial_balance=Decimal("1000.00"),
        )
        for m in ("unordered", "ordered")
    ]
    _print_table(
        "Suite C: Live Deadlock Arena (2 Wallets, INR 2000.00 Total, 60 Transfers)",
        ["Mode", "Committed", "40P01 Deadlocks", "W1 Bal", "W2 Bal", "Total Conserved", "4/4 ACID"],
        [
            [
                r["mode"],
                str(r["status_counts"]["COMMITTED"]),
                str(r["deadlocks_detected"]),
                f"INR {r['wallet_1_balance']}",
                f"INR {r['wallet_2_balance']}",
                f"INR {r['total_balance']}",
                "PASS" if r["audit"]["all_passed"] else "FAIL",
            ]
            for r in deadlock_results
        ],
    )

    # Suite D: Idempotency Replay Guard
    idem_result = run_idempotency_suite(
        num_replays=20,
        debit_amount=Decimal("100.00"),
        initial_balance=Decimal("1000.00"),
        model="atomic_cte",
    )
    _print_table(
        "Suite D: Idempotency Replay Guard (20 Concurrent Replays, Same UUID)",
        ["Model", "Committed", "Duplicate Blocked", "Initial Bal", "Final Bal", "4/4 ACID"],
        [
            [
                idem_result["model"],
                str(idem_result["status_counts"]["COMMITTED"]),
                str(idem_result["status_counts"]["DUPLICATE_IDEMPOTENT"]),
                f"INR {idem_result['initial_balance']}",
                f"INR {idem_result['final_wallet_1_balance']}",
                "PASS" if idem_result["audit"]["all_passed"] else "FAIL",
            ]
        ],
    )

    # EXPLAIN (ANALYZE, BUFFERS)
    plans = run_explain_plans()
    explain_path = ROOT_DIR / "explain_plans.txt"
    explain_content = (
        "====================================================================\n"
        "EXPLAIN (ANALYZE, BUFFERS) - Pessimistic FOR UPDATE\n"
        f"Query: {plans['pessimistic_for_update']['query']}\n"
        "====================================================================\n"
        f"{plans['pessimistic_for_update']['plan']}\n\n"
        "====================================================================\n"
        "EXPLAIN (ANALYZE, BUFFERS) - Atomic CTE Withdrawal\n"
        f"Query: {plans['atomic_cte']['query']}\n"
        "====================================================================\n"
        f"{plans['atomic_cte']['plan']}\n"
    )
    explain_path.write_text(explain_content, encoding="utf-8")
    print(f"\nSaved EXPLAIN plans -> {explain_path}")

    chart_path = ROOT_DIR / "benchmark_results.png"
    _save_charts(hot_row_results, dist_results, deadlock_results, idem_result, chart_path)
    print(f"Saved benchmark chart -> {chart_path}")

    # Automated verification checks
    baseline_res = hot_row_results[0]
    safe_hot_results = hot_row_results[1:]
    unordered_res, ordered_res = deadlock_results

    assert not baseline_res["audit"]["all_passed"], "Expected baseline to fail Invariant 1 under Barrier"
    for r in safe_hot_results + dist_results + deadlock_results + [idem_result]:
        assert r["audit"]["all_passed"], f"ACID invariant failed for {r['suite']} / {r.get('model') or r.get('mode')}"
    assert unordered_res["deadlocks_detected"] > 0, "Expected unordered transfers to trigger >=1 40P01 deadlock"
    assert ordered_res["deadlocks_detected"] == 0, "Expected ordered transfers to have 0 deadlocks"
    assert ordered_res["total_balance"] == "2000.00", "Expected INR 2000.00 conservation"
    assert idem_result["status_counts"]["COMMITTED"] == 1
    assert idem_result["status_counts"]["DUPLICATE_IDEMPOTENT"] == 19
    assert idem_result["final_wallet_1_balance"] == "900.00"

    print("\nAll benchmark assertions PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
