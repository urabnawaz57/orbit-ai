"use client";
import AITradeNav from "../../components/AITradeNav";
// File: frontend/app/ai-trade/page.tsx
// Purpose: AI Trade landing page (service health + navigation)
// Version: 1.0.0

import Link from "next/link";
import { useEffect, useState } from "react";

import { health as aiHealth, getConstants as getAIDocsConstants }
  from "../../lib/ai-docs-api";
import { health as compHealth } from "../../lib/compliance-api";

type Health = { ok: boolean; service: string; version: string };

interface Constants {
  allowed_doc_types?: string[];
  max_size_mb?: number;
  max_files?: number;
}

export default function AITradeLandingPage() {
  const [ai, setAI] = useState<Health | null>(null);
  const [comp, setComp] = useState<Health | null>(null);
  const [constants, setConstants] = useState<Constants | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const h1 = await aiHealth();
        if (!cancelled) setAI(h1);
      } catch {
        if (!cancelled) setAI({ ok: false, service: "ai-docs", version: "?" });
      }
      try {
        const h2 = await compHealth();
        if (!cancelled) setComp(h2);
      } catch {
        if (!cancelled) setComp({ ok: false, service: "compliance", version: "?" });
      }
      try {
        const c = await getAIDocsConstants();
        if (!cancelled) setConstants(c as Constants);
      } catch {
        /* ignore */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="p-8 max-w-4xl mx-auto">
      <AITradeNav />
      <h1 className="text-3xl font-bold mb-2">AI Trade</h1>
      <p className="text-gray-600 mb-6">
        Upload international trade documents, extract 24 standardized fields,
        run 16 UCP 600 cross-checks, and screen for compliance (sanctions,
        dual-use, AML, PEP, adverse media, export control).
      </p>

      <div className="grid grid-cols-2 gap-4 mb-8">
        <div className="border rounded p-4">
          <div className="text-sm text-gray-500">AI Docs Service</div>
          <div className="font-mono">
            {ai === null ? "checking…" : ai.ok ? "ONLINE" : "OFFLINE"}
          </div>
        </div>
        <div className="border rounded p-4">
          <div className="text-sm text-gray-500">Compliance Service</div>
          <div className="font-mono">
            {comp === null ? "checking…" : comp.ok ? "ONLINE" : "OFFLINE"}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-4">
        <Link
          href="/ai-trade/upload"
          className="border rounded p-6 hover:bg-gray-50 block"
        >
          <div className="text-lg font-semibold mb-1">
            Upload Single Document
          </div>
          <div className="text-sm text-gray-600">
            Extract 24 fields from one PDF (invoice, packing list, or B/L).
          </div>
        </Link>
        <Link
          href="/ai-trade/analyze"
          className="border rounded p-6 hover:bg-gray-50 block"
        >
          <div className="text-lg font-semibold mb-1">Analyze Multiple</div>
          <div className="text-sm text-gray-600">
            Cross-validate 2–5 documents (14 deterministic + 2 AI checks).
          </div>
        </Link>
      </div>

      {constants && (
        <div className="mt-8 text-sm text-gray-500">
          Allowed types: {(constants.allowed_doc_types || []).join(", ")} — Max{" "}
          {constants.max_size_mb} MB, up to {constants.max_files} files.
        </div>
      )}
    </div>
  );
}
