// File: frontend/app/legal/ai-disclaimer/page.tsx
// Purpose: AI Disclaimer (bilingual EN + UR, from backend)
// Version: 1.0.0

"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Card, SectionHeading, StatusPill, Spinner } from "@/components/ui/primitives";
import { getAIDisclaimer, type AILiabilityPayload } from "@/lib/legal-api";

function IconAlert() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
      <line x1="12" y1="9" x2="12" y2="13" />
      <line x1="12" y1="17" x2="12.01" y2="17" />
    </svg>
  );
}

export default function AIDisclaimerPage() {
  const [payload, setPayload] = useState<AILiabilityPayload | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      try {
        const p = await getAIDisclaimer();
        setPayload(p);
      } catch {
        setPayload({
          en: "AI-assisted only. Human verification required.",
          ur: "صرف AI کی معاونت۔ انسانی تصدیق لازمی ہے۔",
          pakistan_customs_notice: "Pakistan Customs Act 1969 — false statements are criminal.",
          version: "1.0.0",
        });
      } finally { setLoading(false); }
    })();
  }, []);

  return (
    <div className="max-w-3xl mx-auto px-4 sm:px-6 py-10">
      <Link href="/legal" className="text-sm text-brand-600 hover:underline">
        ← All Legal Documents
      </Link>

      <SectionHeading
        icon={<IconAlert />}
        title="AI Disclaimer"
        subtitle="Important: ORBIT is AI-assisted. Final decisions require human verification."
        actions={loading ? <Spinner size={14} /> : <StatusPill status={"v" + (payload?.version || "1.0.0")} />}
      />

      <Card className="p-6 sm:p-8 space-y-5">
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <strong>Read carefully before relying on any AI output.</strong>
        </div>

        {loading ? (
          <div className="text-center py-6"><Spinner size={20} /></div>
        ) : (
          <>
            <section>
              <h2 className="text-sm font-semibold text-slate-900 mb-2">English</h2>
              <p className="text-sm text-slate-700 leading-relaxed">{payload?.en}</p>
            </section>

            <section>
              <h2 className="text-sm font-semibold text-slate-900 mb-2" dir="rtl">
                اردو
              </h2>
              <p className="text-sm text-slate-700 leading-relaxed text-right" dir="rtl">
                {payload?.ur}
              </p>
            </section>

            <section>
              <h2 className="text-sm font-semibold text-slate-900 mb-2">
                Pakistan Customs Act 1969 Notice
              </h2>
              <p className="text-sm text-slate-700 leading-relaxed">
                {payload?.pakistan_customs_notice}
              </p>
            </section>

            <section className="pt-4 border-t border-slate-100">
              <h3 className="text-xs font-semibold text-slate-800 mb-2 uppercase tracking-wide">
                What this means for you
              </h3>
              <ul className="list-disc pl-5 text-sm text-slate-700 space-y-1">
                <li>Always review AI-extracted fields before confirming.</li>
                <li>Verify HS codes with a licensed customs agent when in doubt.</li>
                <li>Sanctions screening is guidance — final compliance decision is yours.</li>
                <li>ORBIT&apos;s liability is limited to the fees paid (see Terms §8).</li>
              </ul>
            </section>
          </>
        )}

        <div className="pt-4 border-t border-slate-100 text-xs text-slate-500">
          Version {payload?.version || "1.0.0"} · Last updated: 2026-10-11 · ORBIT Trust Core
        </div>
      </Card>
    </div>
  );
}