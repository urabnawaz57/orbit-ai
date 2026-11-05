// File: frontend/components/AIDocsPanel.tsx
// Purpose: Embedded AI Docs panel — international-level design
// Version: 2.1.0

"use client";

import { useState } from "react";

import { analyzeMultiple, confirmDecision } from "@/lib/ai-docs-api";
import type { DocType, MultiDocumentResult } from "@/lib/ai-trade-types";
import {
  Card, StatusPill, SectionHeading, EmptyState, Spinner,
  PrimaryButton, SecondaryButton, SelectInput,
} from "@/components/ui/primitives";

interface Props {
  transactionId: string;
  onComplianceReady?: () => void;
}

const DOC_TYPES: { value: DocType; label: string }[] = [
  { value: "commercial_invoice", label: "Commercial Invoice (380)" },
  { value: "packing_list", label: "Packing List (271)" },
  { value: "bill_of_lading", label: "Bill of Lading (705)" },
];

interface Slot { file: File | null; docType: DocType; }

function IconDoc() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <polyline points="14 2 14 8 20 8" />
      <line x1="16" y1="13" x2="8" y2="13" />
      <line x1="16" y1="17" x2="8" y2="17" />
    </svg>
  );
}

function IconCheck() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="20 6 9 17 4 12" />
    </svg>
  );
}

function IconSparkle() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 3l1.9 5.8L20 12l-6.1 3.2L12 21l-1.9-5.8L4 12l6.1-3.2L12 3z" />
    </svg>
  );
}

export default function AIDocsPanel({ transactionId, onComplianceReady }: Props) {
  const [slots, setSlots] = useState<Slot[]>([
    { file: null, docType: "commercial_invoice" },
    { file: null, docType: "packing_list" },
  ]);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<MultiDocumentResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [confirmLoading, setConfirmLoading] = useState(false);

  function updateSlot(i: number, patch: Partial<Slot>) {
    setSlots((prev) => prev.map((s, idx) => (idx === i ? { ...s, ...patch } : s)));
  }
  function addSlot() {
    if (slots.length >= 5) return;
    setSlots((prev) => [...prev, { file: null, docType: "bill_of_lading" }]);
  }
  function removeSlot(i: number) {
    if (slots.length <= 2) return;
    setSlots((prev) => prev.filter((_, idx) => idx !== i));
  }

  async function handleAnalyze(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const files = slots.map((s) => s.file).filter((f): f is File => !!f);
    if (files.length < 2) { setError("At least 2 documents required."); return; }
    if (files.length !== slots.length) { setError("Every slot must have a file selected."); return; }
    setLoading(true); setError(null); setResult(null); setConfirmed(false);
    try {
      const r = await analyzeMultiple(files, slots.map((s) => s.docType), { transactionId });
      setResult(r);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  async function handleConfirm() {
    if (!result) return;
    setConfirmLoading(true);
    try {
      await confirmDecision(true, { transactionId, previousHash: result.latest_hash });
      setConfirmed(true);
      if (onComplianceReady) setTimeout(onComplianceReady, 400);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setConfirmLoading(false);
    }
  }

  const cv = result?.combined_validation;
  const firstDoc = result?.documents?.[0];
  const chainValid = firstDoc?.audit_chain_valid ?? false;

  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-6 py-6 sm:py-8">
      <SectionHeading
        icon={<IconDoc />}
        title="AI Docs"
        subtitle="Upload 2–5 trade documents. 14 deterministic UCP 600 checks + 2 AI semantic checks — weighted confidence, SHA-256 audit chain."
      />

      <Card className="p-4 sm:p-6 mb-6">
        <form onSubmit={handleAnalyze} className="space-y-3">
          {slots.map((slot, i) => (
            <div key={i} className="flex flex-col sm:flex-row sm:items-center gap-3 p-3 rounded-lg border border-slate-200 hover:border-slate-300 transition-colors bg-slate-50/40">
              <div className="flex items-center gap-3 sm:w-auto">
                <div className="w-7 h-7 rounded-full bg-white border border-slate-200 text-slate-600 text-xs font-semibold flex items-center justify-center shrink-0">
                  {i + 1}
                </div>
                <div className="flex-1 sm:w-56 sm:flex-initial">
                  <SelectInput
                    value={slot.docType}
                    onChange={(e) => updateSlot(i, { docType: e.target.value as DocType })}
                  >
                    {DOC_TYPES.map((d) => (
                      <option key={d.value} value={d.value}>{d.label}</option>
                    ))}
                  </SelectInput>
                </div>
              </div>
              <div className="flex-1 min-w-0">
                <input
                  type="file"
                  accept="application/pdf"
                  onChange={(e) => updateSlot(i, { file: e.target.files?.[0] ?? null })}
                  className="block w-full text-xs text-slate-600 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:text-xs file:font-medium file:bg-blue-50 file:text-blue-700 hover:file:bg-blue-100 cursor-pointer"
                />
              </div>
              {slots.length > 2 && (
                <button type="button" onClick={() => removeSlot(i)}
                  className="text-slate-400 hover:text-red-600 text-lg leading-none px-2 self-end sm:self-auto"
                  aria-label="Remove slot">×</button>
              )}
            </div>
          ))}

          <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3 pt-2">
            {slots.length < 5 && (
              <SecondaryButton type="button" onClick={addSlot}>+ Add slot</SecondaryButton>
            )}
            <PrimaryButton type="submit" loading={loading}>
              {loading ? "Analyzing…" : "Cross-Validate"}
            </PrimaryButton>
          </div>
        </form>

        {error && (
          <div className="mt-4 text-sm text-red-700 bg-red-50 border border-red-200 rounded-lg px-4 py-2">
            {error}
          </div>
        )}
      </Card>

      {!result && !loading && (
        <Card>
          <EmptyState
            icon={<IconSparkle />}
            title="No analysis yet"
            description="Upload at least 2 trade documents and press Cross-Validate to see results here."
          />
        </Card>
      )}

      {loading && (
        <Card className="p-12 text-center">
          <div className="text-blue-600 mb-3"><Spinner size={28} /></div>
          <div className="text-sm text-slate-600">Extracting fields, running UCP 600 checks…</div>
        </Card>
      )}

      {result && cv && (
        <div className="space-y-5">
          <Card className="p-5 sm:p-6">
            <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 sm:gap-8 w-full sm:w-auto">
                <div>
                  <div className="text-xs uppercase tracking-wide text-slate-400 font-medium mb-1">Overall</div>
                  <StatusPill status={cv.status} className="text-sm px-3 py-1" />
                </div>
                <div>
                  <div className="text-xs uppercase tracking-wide text-slate-400 font-medium mb-1">Confidence</div>
                  <div className="text-2xl font-bold text-slate-900 tabular-nums">
                    {cv.confidence.toFixed(1)}<span className="text-base font-medium text-slate-400">%</span>
                  </div>
                </div>
                <div>
                  <div className="text-xs uppercase tracking-wide text-slate-400 font-medium mb-1">Checks</div>
                  <div className="text-2xl font-bold text-slate-900 tabular-nums">{cv.total_checks}</div>
                </div>
                <div>
                  <div className="text-xs uppercase tracking-wide text-slate-400 font-medium mb-1">Audit Chain</div>
                  <div className={"text-sm font-semibold " + (chainValid ? "text-emerald-600" : "text-red-600")}>
                    {chainValid ? "Verified" : "Broken"}
                  </div>
                </div>
              </div>
              {!confirmed ? (
                <PrimaryButton onClick={handleConfirm} loading={confirmLoading}
                  className="!bg-emerald-600 hover:!bg-emerald-700 w-full sm:w-auto justify-center">
                  Confirm &amp; Run Compliance →
                </PrimaryButton>
              ) : (
                <span className="inline-flex items-center gap-2 text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2 text-sm font-semibold w-full sm:w-auto justify-center">
                  <IconCheck /> Confirmed
                </span>
              )}
            </div>
          </Card>

          <div className="grid md:grid-cols-2 gap-5">
            <Card className="p-4 sm:p-5">
              <div className="text-sm font-semibold text-slate-800 mb-3 flex items-center justify-between">
                <span>Deterministic Checks</span>
                <span className="text-xs font-normal text-slate-400">UCP 600 · 14 checks</span>
              </div>
              <ul className="divide-y divide-slate-100">
                {cv.deterministic.checks.map((c) => (
                  <li key={c.number} className="flex items-center justify-between py-2 text-sm gap-2">
                    <span className="flex items-center gap-2 min-w-0">
                      <span className="text-xs text-slate-400 tabular-nums w-5 shrink-0">{c.number}.</span>
                      <span className="text-slate-700 truncate">{c.name}</span>
                    </span>
                    <StatusPill status={c.status} />
                  </li>
                ))}
              </ul>
            </Card>

            <Card className="p-4 sm:p-5">
              <div className="text-sm font-semibold text-slate-800 mb-3 flex items-center justify-between">
                <span>Semantic Checks</span>
                <span className="text-xs font-normal text-slate-400">AI · 2 checks</span>
              </div>
              <ul className="divide-y divide-slate-100">
                {cv.semantic.checks.map((c) => (
                  <li key={c.number} className="flex items-center justify-between py-2 text-sm gap-2">
                    <span className="flex items-center gap-2 min-w-0">
                      <span className="text-xs text-slate-400 tabular-nums w-5 shrink-0">{c.number}.</span>
                      <span className="text-slate-700 truncate">{c.name}</span>
                    </span>
                    <StatusPill status={c.status} />
                  </li>
                ))}
              </ul>
              <div className="mt-4 pt-3 border-t border-slate-100 text-xs text-slate-500 break-all">
                Latest hash: <span className="font-mono">{result.latest_hash.slice(0, 20)}…</span>
              </div>
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
