"use client";
import AITradeNav from "../../../components/AITradeNav";
// File: frontend/app/ai-trade/analyze/page.tsx
// Purpose: Multi-document cross-validation UI
// Version: 1.1.0

import Link from "next/link";
import { useState } from "react";

import { analyzeMultiple } from "../../../lib/ai-docs-api";
import type { DocType, MultiDocumentResult }
  from "../../../lib/ai-trade-types";

const DOC_TYPES: { value: DocType; label: string }[] = [
  { value: "commercial_invoice", label: "Commercial Invoice" },
  { value: "packing_list", label: "Packing List" },
  { value: "bill_of_lading", label: "Bill of Lading" },
];

interface Slot {
  file: File | null;
  docType: DocType;
}

function statusColor(s: string) {
  if (s === "PASS" || s === "match" || s === "pass") return "text-green-600";
  if (s === "FAIL" || s === "mismatch" || s === "fail") return "text-red-600";
  return "text-yellow-600";
}

export default function AnalyzePage() {
  const [slots, setSlots] = useState<Slot[]>([
    { file: null, docType: "commercial_invoice" },
    { file: null, docType: "packing_list" },
  ]);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<MultiDocumentResult | null>(null);
  const [error, setError] = useState<string | null>(null);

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

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const files = slots.map((s) => s.file).filter((f): f is File => !!f);
    if (files.length < 2) {
      setError("At least 2 documents required");
      return;
    }
    if (files.length !== slots.length) {
      setError("Every slot must have a file selected");
      return;
    }
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const r = await analyzeMultiple(
        files,
        slots.map((s) => s.docType)
      );
      setResult(r);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="p-8 max-w-5xl mx-auto">
      <AITradeNav />
      <Link href="/ai-trade" className="text-sm text-blue-600">
        ← Back
      </Link>
      <h1 className="text-2xl font-bold my-4">Analyze Multiple Documents</h1>
      <p className="text-gray-600 mb-6">
        14 deterministic UCP 600 checks + 2 AI semantic checks. Produces a
        weighted confidence score and a verified audit chain.
      </p>

      <form onSubmit={handleSubmit} className="space-y-3">
        {slots.map((slot, i) => (
          <div key={i} className="border rounded p-3 flex items-center gap-3">
            <span className="text-sm w-6">{i + 1}.</span>
            <select
              value={slot.docType}
              onChange={(e) =>
                updateSlot(i, { docType: e.target.value as DocType })
              }
              className="border rounded px-2 py-1 text-sm"
            >
              {DOC_TYPES.map((d) => (
                <option key={d.value} value={d.value}>
                  {d.label}
                </option>
              ))}
            </select>
            <input
              type="file"
              accept="application/pdf"
              onChange={(e) =>
                updateSlot(i, { file: e.target.files?.[0] ?? null })
              }
              className="text-sm flex-1"
            />
            {slots.length > 2 && (
              <button
                type="button"
                onClick={() => removeSlot(i)}
                className="text-red-600 text-sm"
              >
                remove
              </button>
            )}
          </div>
        ))}

        <div className="flex gap-3">
          {slots.length < 5 && (
            <button
              type="button"
              onClick={addSlot}
              className="text-sm text-blue-600"
            >
              + Add slot
            </button>
          )}
          <button
            type="submit"
            disabled={loading}
            className="bg-blue-600 text-white rounded px-4 py-2 disabled:opacity-50"
          >
            {loading ? "Analyzing…" : "Cross-Validate"}
          </button>
        </div>
      </form>

      {error && <div className="mt-4 text-red-600">{error}</div>}

      {result && (
        <div className="mt-8 space-y-4">
          <div className="border rounded p-4 flex items-center gap-6">
            <div>
              <div className="text-sm text-gray-500">Overall</div>
              <div className={"font-bold " + statusColor(result.combined_validation.status)}>
                {result.combined_validation.status}
              </div>
            </div>
            <div>
              <div className="text-sm text-gray-500">Confidence</div>
              <div className="font-bold">
                {result.combined_validation.confidence.toFixed(2)}%
              </div>
            </div>
            <div>
              <div className="text-sm text-gray-500">Total Checks</div>
              <div className="font-bold">
                {result.combined_validation.total_checks}
              </div>
            </div>
          </div>

          <div className="border rounded p-4">
            <div className="font-semibold mb-2">Deterministic Checks (14)</div>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-gray-500 border-b">
                  <th className="py-1">#</th>
                  <th>Check</th>
                  <th>Status</th>
                  <th>Values</th>
                </tr>
              </thead>
              <tbody>
                {result.combined_validation.deterministic.checks.map((c) => (
                  <tr key={c.number} className="border-b">
                    <td className="py-1">{c.number}</td>
                    <td>{c.name}</td>
                    <td className={statusColor(c.status)}>{c.status}</td>
                    <td className="font-mono text-xs">
                      {JSON.stringify(c.values).slice(0, 80)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="border rounded p-4">
            <div className="font-semibold mb-2">Semantic Checks (2 AI)</div>
            <table className="w-full text-sm">
              <tbody>
                {result.combined_validation.semantic.checks.map((c) => (
                  <tr key={c.number} className="border-b">
                    <td className="py-1">{c.number}</td>
                    <td>{c.name}</td>
                    <td className={statusColor(c.status)}>{c.status}</td>
                    <td className="font-mono text-xs">
                      {JSON.stringify(c.values).slice(0, 80)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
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
