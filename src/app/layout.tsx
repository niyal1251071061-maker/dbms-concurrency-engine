import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "High-Concurrency Financial Ledger Engine V2",
  description:
    "ACID concurrency models, deadlock arena, idempotency replay guard, and PostgreSQL lock telemetry.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-[#060911] text-slate-100 antialiased selection:bg-emerald-500/30 selection:text-emerald-200">
        {children}
      </body>
    </html>
  );
}
