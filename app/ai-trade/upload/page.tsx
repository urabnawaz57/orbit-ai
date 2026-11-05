"use client";
import AITradeNav from "../../../components/AITradeNav";
// File: frontend/app/ai-trade/upload/page.tsx
// Purpose: Single document upload + analysis result view
// Version: 1.0.0

import Link from "next/link";
import { useState } from "react";

import { uploadDocument } from "../../../lib/ai-docs-api";
import type { DocType, SingleDocumentResult }
  from "../../../lib/ai-trade-types";

const DOC_TYPES: { value: DocType; label: string }[] = [
  { value: "commercial_invoice", label: "Commercial Invoice" },
  { value: "packing_list", label: "Packing List" },
  { value: "bill_of_lading", label: "Bill of Lading" },
];

export default function UploadPage() {
  const [file, setFile] = useState<File | null>(null);
  const [docType, setDocType] = useState<DocType>("commercial_invoice");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<SingleDocumentResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const r = await uploadDocument(file, docType);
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
      <h1 className="text-2xl font-bold my-4">Upload Trade Document</h1>

      <form onSubmit={handleSubmit} className="space-y-4 max-w-md">
        <div>
          <label className="block text-sm font-medium mb-1">Document Type</label>
          <select
            value={docType}
            onChange={(e) => setDocType(e.target.value as DocType)}
            className="border rounded px-3 py-2 w-full"
          >
            {DOC_TYPES.map((d) => (
              <option key={d.value} value={d.value}>
                {d.label}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="block text-sm font-medium mb-1">
            PDF File (max 20 MB)
          </label>
          <input
            type="file"
            accept="application/pdf"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="block w-full text-sm"
          />
        </div>

        <button
          type="submit"
          disabled={!file || loading}
          className="bg-blue-600 text-white rounded px-4 py-2 disabled:opacity-50"
        >
          {loading ? "Analyzing…" : "Analyze"}
        </button>
      </form>

      {error && <div className="mt-4 text-red-600">{error}</div>}

      {result && (
        <div className="mt-8 space-y-4">
          <div className="border rounded p-4">
            <div className="text-sm text-gray-500">SHA-256</div>
            <div className="font-mono text-xs break-all">
              {result.file_sha256}
            </div>
          </div>

          <div className="border rounded p-4">
            <div className="font-semibold mb-2">Validation</div>
            <div
              className={
                result.validation.ok ? "text-green-600" : "text-red-600"
              }
            >
              {result.validation.ok ? "PASSED" : "FAILED"}
            </div>
            {result.validation.errors.length > 0 && (
              <ul className="list-disc pl-5 mt-2 text-sm">
                {result.validation.errors.map((e, i) => (
                  <li key={i}>{e}</li>
                ))}
              </ul>
            )}
          </div>

          {result.hs_enrichment && result.hs_enrichment.ok && (
            <div className="border rounded p-4">
              <div className="font-semibold mb-2">
                HS Code: {result.hs_enrichment.normalized}
              </div>
              <div className="text-sm">
                Chapter {result.hs_enrichment.chapter} —{" "}
                {result.hs_enrichment.chapter_description}
              </div>
              <div className="text-sm text-gray-600">
                Section {result.hs_enrichment.section} —{" "}
                {result.hs_enrichment.section_description}
              </div>
            </div>
          )}

          {result.risk_band && (
            <div className="border rounded p-4">
              <div className="text-sm text-gray-500">Risk Band</div>
              <div className="font-mono">{result.risk_band}</div>
            </div>
          )}

          <div className="border rounded p-4">
            <div className="font-semibold mb-2">Extracted Fields (24)</div>
            <table className="w-full text-sm">
              <tbody>
                {Object.entries(result.fields).map(([k, v]) => (
                  <tr key={k} className="border-b">
                    <td className="py-1 font-mono text-xs text-gray-600">
                      {k}
                    </td>
                    <td className="py-1">
                      {v === null ? (
                        <span className="text-gray-400">—</span>
                      ) : (
                        String(v)
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="border rounded p-4">
            <div className="font-semibold mb-2">
              Audit Chain ({result.audit_chain.length} entries)
            </div>
            <div
              className={
                result.audit_chain_valid ? "text-green-600" : "text-red-600"
              }
            >
              {result.audit_chain_valid ? "VERIFIED" : "BROKEN"}
            </div>
            <ul className="text-xs font-mono mt-2 space-y-1">
              {result.audit_chain.map((e, i) => (
                <li key={i}>
                  {e.action} → {e.hash.slice(0, 16)}…
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </div>
  );
}
