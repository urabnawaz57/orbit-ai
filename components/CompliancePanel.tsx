// File: frontend/components/CompliancePanel.tsx
// Purpose: Embedded Compliance panel — international-level design
// Version: 2.1.0

"use client";

import { useEffect, useState } from "react";

import {
  runComplianceCheckForTransaction,
  submitOverride,
} from "@/lib/compliance-api";
import type { ComplianceCheckResult, DocumentFields } from "@/lib/ai-trade-types";
import {
  Card, StatusPill, SectionHeading, EmptyState, Spinner,
  PrimaryButton, FieldLabel, TextInput,
} from "@/components/ui/primitives";

interface Props { transactionId: string; }

const CHECK_LABELS: Record<string, { name: string; std: string }> = {
  sanctions:      { name: "Sanctions Screening", std: "OFAC · UN · EU · UK" },
  country:        { name: "Country / Embargo",   std: "ISO 3166 · UN SC" },
  dual_use:       { name: "Dual-Use Goods",      std: "EU 2021/821 · Wassenaar" },
  aml:            { name: "AML Patterns",        std: "FATF R.20" },
  pep:            { name: "PEP Screening",       std: "FATF R.12" },
  adverse_media:  { name: "Adverse Media",       std: "FATF R.12" },
  export_control: { name: "Export Control",      std: "BIS EAR · EU" },
};

function IconShield() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
    </svg>
  );
}

function IconAlert() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
      <line x1="12" y1="9" x2="12" y2="13" />
      <line x1="12" y1="17" x2="12.01" y2="17" />
    </svg>
  );
}

export default function CompliancePanel({ transactionId }: Props) {
  const [buyerName, setBuyerName] = useState("");
  const [sellerName, setSellerName] = useState("");
  const [buyerAddress, setBuyerAddress] = useState("");
  const [sellerAddress, setSellerAddress] = useState("");
  const [hsCode, setHsCode] = useState("");
  const [amount, setAmount] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<ComplianceCheckResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [overrideReason, setOverrideReason] = useState("");
  const [overrideDone, setOverrideDone] = useState(false);

  useEffect(() => {
    setResult(null); setError(null); setOverrideDone(false);
  }, [transactionId]);

  async function handleRun(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setLoading(true); setError(null); setOverrideDone(false);
    try {
      const fields: Partial<DocumentFields> = {
        buyer_name: buyerName || null,
        seller_name: sellerName || null,
        buyer_address: buyerAddress || null,
        seller_address: sellerAddress || null,
        hs_code: hsCode || null,
      };
      const amt = amount ? parseInt(amount, 10) : undefined;
      const r = await runComplianceCheckForTransaction(transactionId, fields, { amount: amt, transactionId });
      setResult(r);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  async function handleOverride(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (overrideReason.trim().length < 5) {
      setError("Override reason must be at least 5 characters.");
      return;
    }
    try {
      await submitOverride(transactionId, overrideReason.trim(), {
        previousHash: result?.latest_hash, transactionId,
      });
      setOverrideDone(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  const showOverride = !!(result && (
    result.overall === "FLAGGED" ||
    result.overall === "BLOCKED" ||
    result.overall === "REVIEW"
  ));

  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-6 py-6 sm:py-8">
      <SectionHeading
        icon={<IconShield />}
        title="Compliance Engine"
        subtitle="7 international checks. AI-assisted — human verification required for final decision."
      />

      <Card className="p-4 sm:p-6 mb-6">
        <form onSubmit={handleRun} className="space-y-4">
          <div className="grid md:grid-cols-2 gap-4">
            <div>
              <FieldLabel>Buyer Name</FieldLabel>
              <TextInput value={buyerName} onChange={(e) => setBuyerName(e.target.value)} placeholder="e.g., Acme Traders LLC" />
            </div>
            <div>
              <FieldLabel>Seller Name</FieldLabel>
              <TextInput value={sellerName} onChange={(e) => setSellerName(e.target.value)} placeholder="e.g., Global Exports Ltd" />
            </div>
            <div>
              <FieldLabel>Buyer Address (ISO country)</FieldLabel>
              <TextInput value={buyerAddress} onChange={(e) => setBuyerAddress(e.target.value)} placeholder="e.g., Dubai, AE" />
            </div>
            <div>
              <FieldLabel>Seller Address (ISO country)</FieldLabel>
              <TextInput value={sellerAddress} onChange={(e) => setSellerAddress(e.target.value)} placeholder="e.g., Karachi, PK" />
            </div>
            <div>
              <FieldLabel>HS Code</FieldLabel>
              <TextInput value={hsCode} onChange={(e) => setHsCode(e.target.value)} placeholder="e.g., 610910" />
            </div>
            <div>
              <FieldLabel>Amount (cents, optional)</FieldLabel>
              <TextInput value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="e.g., 50000" inputMode="numeric" />
            </div>
          </div>
          <div className="flex items-center gap-3 pt-1">
            <PrimaryButton type="submit" loading={loading} className="w-full sm:w-auto justify-center">
              {loading ? "Running 7 checks…" : "Run Compliance Check"}
            </PrimaryButton>
          </div>
        </form>
        {error && (
          <div className="mt-4 text-sm text-red-700 bg-red-50 border border-red-200 rounded-lg px-4 py-2">{error}</div>
        )}
      </Card>

      {!result && !loading && (
        <Card>
          <EmptyState
            icon={<IconShield />}
            title="No compliance result yet"
            description="Fill buyer/seller details and press Run Compliance Check. Results are saved to the transaction and hashed into the audit chain."
          />
        </Card>
      )}

      {loading && (
        <Card className="p-12 text-center">
          <div className="text-blue-600 mb-3"><Spinner size={28} /></div>
          <div className="text-sm text-slate-600">Screening names, countries, HS code…</div>
        </Card>
      )}

      {result && (
        <div className="space-y-5">
          <Card className="p-5 sm:p-6">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 sm:gap-8">
              <div>
                <div className="text-xs uppercase tracking-wide text-slate-400 font-medium mb-1">Overall</div>
                <StatusPill status={result.overall} className="text-sm px-3 py-1" />
              </div>
              <div>
                <div className="text-xs uppercase tracking-wide text-slate-400 font-medium mb-1">Confidence</div>
                <div className="text-2xl font-bold text-slate-900 tabular-nums">
                  {result.confidence.toFixed(1)}<span className="text-base font-medium text-slate-400">%</span>
                </div>
              </div>
              <div>
                <div className="text-xs uppercase tracking-wide text-slate-400 font-medium mb-1">Checks</div>
                <div className="text-2xl font-bold text-slate-900 tabular-nums">{result.total_checks}</div>
              </div>
              <div>
                <div className="text-xs uppercase tracking-wide text-slate-400 font-medium mb-1">Audit Chain</div>
                <div className={"text-sm font-semibold " + (result.audit_chain_valid ? "text-emerald-600" : "text-red-600")}>
                  {result.audit_chain_valid ? "Verified" : "Broken"}
                </div>
              </div>
            </div>
          </Card>

          <Card className="p-4 sm:p-5">
            <div className="text-sm font-semibold text-slate-800 mb-3">7 International Checks</div>
            <ul className="divide-y divide-slate-100">
              {Object.entries(result.checks).map(([name, val]) => {
                const obj = val as { overall?: string; status?: string };
                const status = obj.overall || obj.status || "REVIEW";
                const meta = CHECK_LABELS[name] || { name, std: "" };
                return (
                  <li key={name} className="flex items-center justify-between py-3 gap-3">
                    <div className="min-w-0">
                      <div className="text-sm font-medium text-slate-800 truncate">{meta.name}</div>
                      {meta.std && <div className="text-xs text-slate-400 mt-0.5">{meta.std}</div>}
                    </div>
                    <StatusPill status={status} />
                  </li>
                );
              })}
            </ul>
          </Card>

          <Card className="p-4 sm:p-5">
            <div className="text-xs uppercase tracking-wide text-slate-400 font-medium mb-2">Latest Audit Hash (SHA-256)</div>
            <div className="font-mono text-xs text-slate-700 break-all bg-slate-50 border border-slate-200 rounded-lg p-3">
              {result.latest_hash}
            </div>
          </Card>

          {showOverride && (
            <Card className="p-4 sm:p-5 !border-amber-200 !bg-amber-50/50">
              <div className="flex items-start gap-3 mb-3">
                <div className="text-amber-600 mt-0.5"><IconAlert /></div>
                <div>
                  <div className="text-sm font-semibold text-slate-900">Admin Override</div>
                  <div className="text-xs text-slate-600 mt-0.5">
                    Compliance is <strong>{result.overall}</strong>. Final decision requires human verification.
                    Override reason is logged in the SHA-256 audit chain.
                  </div>
                </div>
              </div>
              {!overrideDone ? (
                <form onSubmit={handleOverride} className="space-y-3">
                  <textarea
                    value={overrideReason}
                    onChange={(e) => setOverrideReason(e.target.value)}
                    placeholder="Reason (min 5 chars) — e.g., Verified with bank reference XYZ"
                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                    rows={3}
                  />
                  <button type="submit"
                    className="inline-flex items-center gap-2 bg-red-600 hover:bg-red-700 text-white text-sm font-medium rounded-lg px-4 py-2 transition-colors w-full sm:w-auto justify-center">
                    Submit Override
                  </button>
                </form>
              ) : (
                <div className="text-sm text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2">
                  ✓ Override recorded in audit chain
                </div>
              )}
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
