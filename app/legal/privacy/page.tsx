// File: frontend/app/legal/privacy/page.tsx
// Purpose: Privacy Policy (bilingual EN + UR, GDPR + PECA aligned)
// Version: 1.0.0

"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Card, SectionHeading, StatusPill, Spinner } from "@/components/ui/primitives";
import { getVersions } from "@/lib/legal-api";

function IconShield() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
    </svg>
  );
}

export default function PrivacyPage() {
  const [version, setVersion] = useState("1.0.0");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      try {
        const v = await getVersions();
        setVersion(v.privacy || "1.0.0");
      } catch { /* keep default */ } finally { setLoading(false); }
    })();
  }, []);

  return (
    <div className="max-w-3xl mx-auto px-4 sm:px-6 py-10">
      <Link href="/legal" className="text-sm text-brand-600 hover:underline">
        ← All Legal Documents
      </Link>

      <SectionHeading
        icon={<IconShield />}
        title="Privacy Policy"
        subtitle="How we collect, process, and protect your data — compliant with EU GDPR, Pakistan PECA 2016, and SBP data localization."
        actions={loading ? <Spinner size={14} /> : <StatusPill status={"v" + version} />}
      />

      <Card className="p-6 sm:p-8 space-y-6 text-sm text-slate-700 leading-relaxed">
        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">1. Data We Collect</h2>
          <ul className="list-disc pl-5 space-y-1">
            <li><strong>Account data:</strong> name, email, country, phone, company (from signup or Google OAuth).</li>
            <li><strong>Trade documents:</strong> PDFs you upload (invoices, packing lists, B/Ls), their SHA-256 hashes, extracted fields.</li>
            <li><strong>Compliance data:</strong> buyer/seller names, addresses, HS codes, sanction screening results.</li>
            <li><strong>Transaction data:</strong> SafePay escrow records, statuses, timestamps.</li>
            <li><strong>Technical data:</strong> IP address, user-agent, request IDs (for security audit).</li>
            <li><strong>Legal acceptances:</strong> which documents you accepted, at what version, when, from what IP.</li>
          </ul>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">2. Legal Basis (GDPR Article 6)</h2>
          <ul className="list-disc pl-5 space-y-1">
            <li><strong>Contract:</strong> to provide SafePay escrow and trade services.</li>
            <li><strong>Legal obligation:</strong> KYC, sanctions screening, AML (FATF), Pakistan Customs Act.</li>
            <li><strong>Legitimate interest:</strong> fraud prevention, security, system integrity.</li>
            <li><strong>Consent:</strong> marketing emails, optional 2FA enrollment.</li>
          </ul>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">3. Data Residency</h2>
          <p>
            Personal data is stored in an approved data center region in
            compliance with <strong>State Bank of Pakistan</strong> (SBP)
            data localization requirements and <strong>Pakistan PECA 2016</strong>.
            Cross-border transfers comply with EU <strong>GDPR Chapter V</strong>.
          </p>
          <p className="mt-2" dir="rtl">
            ذاتی ڈیٹا SBP اور PECA 2016 کی تعمیل میں منظور شدہ ریجن میں محفوظ کیا جاتا ہے۔
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">4. Encryption</h2>
          <ul className="list-disc pl-5 space-y-1">
            <li><strong>At rest:</strong> AES-256 (FIPS 140-2 validated).</li>
            <li><strong>In transit:</strong> TLS 1.3 minimum, HSTS enforced.</li>
            <li><strong>Passwords:</strong> bcrypt (72-byte max, work factor).</li>
            <li><strong>Audit chain:</strong> SHA-256 (FIPS 180-4) tamper-evident.</li>
          </ul>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">5. Your Rights (GDPR + PECA)</h2>
          <ul className="list-disc pl-5 space-y-1">
            <li>Access — request a copy of your data.</li>
            <li>Rectification — correct inaccurate data.</li>
            <li>Erasure — request account deletion (subject to legal retention).</li>
            <li>Portability — export your data in machine-readable format.</li>
            <li>Object — withdraw consent for marketing.</li>
          </ul>
          <p className="mt-2">
            Contact: <span className="font-mono">privacy@orbit-trust-core.app</span>
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">6. Retention</h2>
          <p>
            Account data is retained while your account is active, and for
            7 years after closure to satisfy Pakistan Customs Act and FATF
            record-keeping requirements. Audit chains are retained
            indefinitely (immutable, SHA-256).
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">7. Third Parties</h2>
          <ul className="list-disc pl-5 space-y-1">
            <li><strong>Supabase</strong> (database, storage) — data processor.</li>
            <li><strong>Render</strong> (backend hosting), <strong>Vercel</strong> (frontend).</li>
            <li><strong>Google</strong> (OAuth login) — only email + name.</li>
            <li><strong>Resend</strong> (transactional emails).</li>
            <li><strong>OpenSanctions</strong> (live sanctions screening — names only, no full docs).</li>
          </ul>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">8. Children</h2>
          <p>
            ORBIT Trust Core is a B2B platform not intended for use by anyone
            under 18. We do not knowingly collect data from minors.
          </p>
        </section>

        <div className="pt-4 border-t border-slate-100 text-xs text-slate-500">
          Version {version} · Last updated: 2026-10-11 · ORBIT Trust Core
        </div>
      </Card>
    </div>
  );
}