// File: frontend/app/legal/terms/page.tsx
// Purpose: Terms of Service (bilingual EN + UR)
// Version: 1.0.0

"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Card, SectionHeading, StatusPill, Spinner } from "@/components/ui/primitives";
import { getVersions } from "@/lib/legal-api";

function IconDoc() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <polyline points="14 2 14 8 20 8" />
    </svg>
  );
}

export default function TermsPage() {
  const [version, setVersion] = useState<string>("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      try {
        const v = await getVersions();
        setVersion(v.terms || "1.0.0");
      } catch {
        setVersion("1.0.0");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  return (
    <div className="max-w-3xl mx-auto px-4 sm:px-6 py-10">
      <Link href="/legal" className="text-sm text-brand-600 hover:underline">
        ← All Legal Documents
      </Link>

      <SectionHeading
        icon={<IconDoc />}
        title="Terms of Service"
        subtitle="Effective upon acceptance. Governed by the laws of Pakistan and applicable international trade regulations."
        actions={
          loading ? <Spinner size={14} /> : <StatusPill status={"v" + version} />
        }
      />

      <Card className="p-6 sm:p-8 space-y-6 text-sm text-slate-700 leading-relaxed">
        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">
            1. Acceptance of Terms
          </h2>
          <p>
            By creating an account, uploading trade documents, or using any
            ORBIT Trust Core service (including SafePay escrow, AI Docs,
            Compliance Engine, or e-signature), you agree to these Terms.
            If you do not agree, do not use the platform.
          </p>
          <p className="mt-2" dir="rtl">
            اکاؤنٹ بنانے، تجارتی دستاویزات اپلوڈ کرنے، یا کسی بھی ORBIT سروس
            (SafePay escrow، AI Docs، Compliance Engine، یا e-signature) کے
            استعمال سے آپ ان شرائط سے متفق ہوتے ہیں۔
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">
            2. Nature of Service — AI-Assisted Only
          </h2>
          <p>
            ORBIT is an <strong>AI-assisted</strong> platform. Extracted
            fields, HS codes, compliance check results, sanctions screening,
            and recommendations are provided as <strong>guidance only</strong>.
            AI output may contain errors. The user is solely responsible for
            independently verifying all information before submitting
            documents to customs, banks, or any regulatory authority.
          </p>
          <p className="mt-2" dir="rtl">
            ORBIT ایک AI-assisted پلیٹ فارم ہے۔ AI کے نتائج صرف رہنمائی کے
            لیے ہیں اور غلطیاں ممکن ہیں۔ کسٹم، بینک یا کسی ریگولیٹری ادارے
            کو دستاویز جمع کرنے سے پہلے تمام معلومات کی تصدیق کرنا صارف کی
            ذمہ داری ہے۔
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">
            3. Pakistan Customs Act 1969 (Sections 32, 32A)
          </h2>
          <p>
            Under Pakistan Customs Act 1969, submitting false or misleading
            statements to customs is a criminal offense. ORBIT strongly
            recommends independent verification of all trade documents with
            a licensed customs agent before submission.
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">
            4. SafePay Escrow
          </h2>
          <p>
            SafePay holds buyer funds in escrow and releases them only upon
            verified delivery. Escrow terms, dispute procedures, and fees
            are governed by the separate Escrow Agreement.
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">
            5. Compliance & Sanctions
          </h2>
          <p>
            You agree not to use ORBIT for transactions that violate
            applicable sanctions (OFAC, UN, EU, UK), export controls (BIS
            EAR, EU 2021/821, Wassenaar Arrangement), or anti-money
            laundering laws (FATF Recommendations). We may suspend or
            terminate accounts pending investigation.
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">
            6. Electronic Signature Consent (eIDAS / ESIGN Act)
          </h2>
          <p>
            By clicking &quot;I agree&quot;, you consent to use electronic
            signatures and records. This consent is legally binding under
            the eIDAS Regulation (EU Regulation 910/2014) and the ESIGN Act
            (US 2000). You may withdraw consent at any time by contacting
            support.
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">
            7. Data Residency & Privacy
          </h2>
          <p>
            Personal data is stored in compliance with Pakistan PECA 2016,
            State Bank of Pakistan (SBP) data localization, and EU GDPR
            Chapter V. See the Privacy Policy and Data Processing Addendum
            for details.
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">
            8. Limitation of Liability
          </h2>
          <p>
            To the maximum extent permitted by law, ORBIT&apos;s aggregate
            liability for any claim arising from use of the service is
            limited to the fees paid by you in the twelve months preceding
            the claim. ORBIT is not liable for indirect, incidental, or
            consequential damages.
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">
            9. Changes to Terms
          </h2>
          <p>
            We may update these Terms. Material changes will require
            re-acceptance. Your continued use after an update constitutes
            acceptance of the revised Terms.
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">
            10. Governing Law
          </h2>
          <p>
            These Terms are governed by the laws of the Islamic Republic of
            Pakistan. Disputes shall be resolved in the courts of Faisalabad,
            Pakistan, unless otherwise required by mandatory consumer
            protection law in your jurisdiction.
          </p>
        </section>

        <div className="pt-4 border-t border-slate-100 text-xs text-slate-500">
          Version {version} · Last updated: 2026-10-11 · ORBIT Trust Core
        </div>
      </Card>
    </div>
  );
}