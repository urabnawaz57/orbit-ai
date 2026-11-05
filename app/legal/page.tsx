// File: frontend/app/legal/page.tsx
// Purpose: Legal documents index (public — no auth required)
// Version: 1.0.0

"use client";

import Link from "next/link";

import { Card, SectionHeading } from "@/components/ui/primitives";
import { LEGAL_DOC_META } from "@/lib/legal-api";

function IconBook() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
      <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
    </svg>
  );
}

export default function LegalIndexPage() {
  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 py-10">
      <SectionHeading
        icon={<IconBook />}
        title="Legal & Compliance"
        subtitle="ORBIT Trust Core operates under international standards: eIDAS (EU), ESIGN Act (US), UNCITRAL MLETR, and Pakistan PECA 2016."
      />

      <div className="grid sm:grid-cols-2 gap-4">
        {Object.entries(LEGAL_DOC_META).map(([key, meta]) => (
          <Link key={key} href={meta.path}>
            <Card className="p-5 hover:border-brand-300 hover:bg-brand-50/30 transition-colors cursor-pointer h-full">
              <div className="text-sm font-semibold text-slate-900">
                {meta.title}
              </div>
              <div className="text-xs text-slate-500 mt-0.5" dir="rtl">
                {meta.titleUr}
              </div>
              <div className="text-xs text-slate-600 mt-3 leading-relaxed">
                {meta.description}
              </div>
              <div className="text-xs text-brand-600 mt-3 font-medium">
                Read →
              </div>
            </Card>
          </Link>
        ))}
      </div>

      <div className="mt-8 text-xs text-slate-500 leading-relaxed">
        <p>
          ORBIT is an AI-assisted trade platform. AI-generated suggestions
          (including extracted fields, HS codes, compliance checks, and
          recommendations) are provided as guidance only. The user is solely
          responsible for verifying all information before submitting
          documents to customs, banks, or any regulatory authority.
        </p>
        <p className="mt-3" dir="rtl">
          ORBIT ایک AI-assisted تجارتی پلیٹ فارم ہے۔ AI کی تجاویز صرف رہنمائی
          کے لیے ہیں۔ کسٹم، بینک یا کسی ریگولیٹری ادارے کو دستاویز جمع کرنے
          سے پہلے تمام معلومات کی تصدیق کرنا صارف کی ذمہ داری ہے۔
        </p>
      </div>
    </div>
  );
}