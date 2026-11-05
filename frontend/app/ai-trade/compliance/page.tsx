"use client";
import AITradeNav from "../../../components/AITradeNav";
// File: frontend/app/ai-trade/compliance/page.tsx
// Purpose: Compliance Engine — run 7 checks + view results
// Version: 1.0.0

import Link from "next/link";
import { useState } from "react";

import { runComplianceCheck } from "../../../lib/compliance-api";
import type { ComplianceCheckResult, DocumentFields }
  from "../../../lib/ai-trade-types";

function statusColor(s: string) {
  if (s === "CLEAR" || s === "PASS") return "text-green-600";
  if (s === "BLOCKED" || s === "MATCH" || s === "FLAGGED")
    return "text-red-600";
  return "text-yellow-600";
}

export default function CompliancePage() {
  const [buyerName, setBuyerName] = useState("");
  const [sellerName, setSellerName] = useState("");
  const [buyerAddress, setBuyerAddress] = useState("");
  const [sellerAddress, setSellerAddress] = useState("");
  const [hsCode, setHsCode] = useState("");
  const [amount, setAmount] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<ComplianceCheckResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const fields: Partial<DocumentFields> = {
        buyer_name: buyerName || null,
        seller_name: sellerName || null,
        buyer_address: buyerAddress || null,
        seller_address: sellerAddress || null,
        hs_code: hsCode || null,
      };
      const amountNum = amount ? parseInt(amount, 10) : undefined;
      const r = await runComplianceCheck(fields, { amount: amountNum });
      setResult(r);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="p-8 max-w-4xl mx-auto">
      <AITradeNav />
      <Link href="/ai-trade" className="text-sm text-blue-600">
        ← Back
      </Link>
      <h1 className="text-2xl font-bold my-4">Compliance Engine</h1>
      <p className="text-gray-600 mb-6">
        7 checks: sanctions, country, dual-use, AML, PEP, adverse media,
        export control.
      </p>

      <form onSubmit={handleSubmit} className="space-y-3 max-w-xl">
        <input value={buyerName} onChange={(e) => setBuyerName(e.target.value)}
          placeholder="Buyer Name" className="border rounded px-3 py-2 w-full" />
        <input value={sellerName} onChange={(e) => setSellerName(e.target.value)}
          placeholder="Seller Name" className="border rounded px-3 py-2 w-full" />
        <input value={buyerAddress} onChange={(e) => setBuyerAddress(e.target.value)}
          placeholder="Buyer Address (e.g., Dubai, AE)"
          className="border rounded px-3 py-2 w-full" />
        <input value={sellerAddress} onChange={(e) => setSellerAddress(e.target.value)}
          placeholder="Seller Address (e.g., Karachi, PK)"
          className="border rounded px-3 py-2 w-full" />
        <input value={hsCode} onChange={(e) => setHsCode(e.target.value)}
          placeholder="HS Code (e.g., 610910)"
          className="border rounded px-3 py-2 w-full" />
        <input value={amount} onChange={(e) => setAmount(e.target.value)}
          placeholder="Amount in cents (optional)"
          className="border rounded px-3 py-2 w-full" />

        <button type="submit" disabled={loading}
          className="bg-blue-600 text-white rounded px-4 py-2 disabled:opacity-50">
          {loading ? "Running…" : "Run Compliance Check"}
        </button>
      </form>

      {error && <div className="mt-4 text-red-600">{error}</div>}

      {result && (
        <div className="mt-8 space-y-4">
          <div className="border rounded p-4 flex items-center gap-6">
            <div>
              <div className="text-sm text-gray-500">Overall</div>
              <div className={"font-bold text-lg " + statusColor(result.overall)}>
                {result.overall}
              </div>
            </div>
            <div>
              <div className="text-sm text-gray-500">Confidence</div>
              <div className="font-bold text-lg">
                {result.confidence.toFixed(2)}%
              </div>
            </div>
            <div>
              <div className="text-sm text-gray-500">Audit Valid</div>
              <div className="font-bold text-lg">
                {result.audit_chain_valid ? "YES" : "NO"}
              </div>
            </div>
          </div>

          <div className="border rounded p-4">
            <div className="font-semibold mb-3">7 Checks</div>
            <ul className="space-y-2 text-sm">
              {Object.entries(result.checks).map(([name, val]) => {
                const overall =
                  (val as { overall?: string; status?: string }).overall ||
                  (val as { status?: string }).status ||
                  "REVIEW";
                return (
                  <li key={name} className="flex items-center gap-3">
                    <span className="w-40 font-mono text-xs">{name}</span>
                    <span className={"font-bold " + statusColor(overall)}>
                      {overall}
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>

          <div className="border rounded p-4">
            <div className="font-semibold mb-2">Latest Audit Hash</div>
            <div className="font-mono text-xs break-all">
              {result.latest_hash}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
