// File: frontend/app/legal/data-processing/page.tsx
// Purpose: Data Processing Addendum (SBP + PECA + GDPR)
// Version: 1.0.0

"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Card, SectionHeading, StatusPill, Spinner } from "@/components/ui/primitives";
import { getVersions } from "@/lib/legal-api";

function IconServer() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <rect x="2" y="3" width="20" height="7" rx="2" />
      <rect x="2" y="14" width="20" height="7" rx="2" />
      <line x1="6" y1="6.5" x2="6.01" y2="6.5" />
      <line x1="6" y1="17.5" x2="6.01" y2="17.5" />
    </svg>
  );
}

export default function DataProcessingPage() {
  const [version, setVersion] = useState("1.0.0");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      try {
        const v = await getVersions();
        setVersion(v.data_processing || "1.0.0");
      } catch { /* default */ } finally { setLoading(false); }
    })();
  }, []);

  return (
    <div className="max-w-3xl mx-auto px-4 sm:px-6 py-10">
      <Link href="/legal" className="text-sm text-brand-600 hover:underline">
        ← All Legal Documents
      </Link>

      <SectionHeading
        icon={<IconServer />}
        title="Data Processing Addendum"
        subtitle="How ORBIT processes data as a data processor for trade, KYC, and compliance purposes."
        actions={loading ? <Spinner size={14} /> : <StatusPill status={"v" + version} />}
      />

      <Card className="p-6 sm:p-8 space-y-6 text-sm text-slate-700 leading-relaxed">
        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">1. Roles</h2>
          <ul className="list-disc pl-5 space-y-1">
            <li><strong>Data Controller:</strong> You (the user/business).</li>
            <li><strong>Data Processor:</strong> ORBIT Trust Core.</li>
            <li><strong>Sub-processors:</strong> Supabase, Render, Vercel, Google, Resend, OpenSanctions.</li>
          </ul>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">2. Processing Purposes</h2>
          <ul className="list-disc pl-5 space-y-1">
            <li>Providing SafePay escrow services.</li>
            <li>AI-assisted document extraction (UN/CEFACT CII, WCO HS).</li>
            <li>UCP 600 cross-validation of trade documents.</li>
            <li>Compliance screening (sanctions, AML, dual-use, export control, PEP, adverse media).</li>
            <li>Audit chain maintenance (SHA-256, tamper-evident).</li>
            <li>Communication (transactional emails only).</li>
          </ul>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">3. Data Residency Guarantee</h2>
          <ul className="list-disc pl-5 space-y-1">
            <li><strong>SBP:</strong> Data stored in approved region (Mumbai `ap-south-1` or equivalent).</li>
            <li><strong>PECA 2016:</strong> Full compliance with Pakistan cybercrime and data protection law.</li>
            <li><strong>GDPR Chapter V:</strong> Cross-border transfers use Standard Contractual Clauses.</li>
          </ul>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">4. Security Measures</h2>
          <ul className="list-disc pl-5 space-y-1">
            <li>AES-256 at rest (FIPS 140-2), TLS 1.3 in transit.</li>
            <li>bcrypt password hashing, JWT HS256 sessions.</li>
            <li>Optional TOTP 2FA (RFC 6238).</li>
            <li>SHA-256 hash chain (FIPS 180-4) for audit integrity.</li>
            <li>Rate limiting, brute-force protection, IP whitelisting (admin).</li>
            <li>Prompt injection defense (OWASP LLM01).</li>
            <li>XXE prevention, size limits, doctype rejection.</li>
          </ul>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">5. Sub-processor List</h2>
          <table className="w-full text-xs mt-2 border border-slate-200 rounded">
            <thead className="bg-slate-50">
              <tr>
                <th className="text-left px-3 py-2 font-semibold">Provider</th>
                <th className="text-left px-3 py-2 font-semibold">Purpose</th>
                <th className="text-left px-3 py-2 font-semibold">Region</th>
              </tr>
            </thead>
            <tbody>
              <tr className="border-t"><td className="px-3 py-2">Supabase</td><td className="px-3 py-2">Database, Storage</td><td className="px-3 py-2">ap-south-1</td></tr>
              <tr className="border-t"><td className="px-3 py-2">Render</td><td className="px-3 py-2">Backend hosting</td><td className="px-3 py-2">Oregon / Mumbai</td></tr>
              <tr className="border-t"><td className="px-3 py-2">Vercel</td><td className="px-3 py-2">Frontend CDN</td><td className="px-3 py-2">Global edge</td></tr>
              <tr className="border-t"><td className="px-3 py-2">Google</td><td className="px-3 py-2">OAuth login</td><td className="px-3 py-2">Global</td></tr>
              <tr className="border-t"><td className="px-3 py-2">Resend</td><td className="px-3 py-2">Transactional email</td><td className="px-3 py-2">US East</td></tr>
              <tr className="border-t"><td className="px-3 py-2">OpenSanctions</td><td className="px-3 py-2">Sanctions screening</td><td className="px-3 py-2">EU</td></tr>
            </tbody>
          </table>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">6. Data Subject Rights</h2>
          <p>
            Requests for access, rectification, erasure, portability, or
            objection should be emailed to{" "}
            <span className="font-mono">privacy@orbit-trust-core.app</span>.
            We respond within 30 days (GDPR) or 21 days (PECA).
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">7. Breach Notification</h2>
          <p>
            In the event of a personal data breach, ORBIT will notify the
            data controller within <strong>72 hours</strong> of becoming aware
            (GDPR Article 33), and PECA authorities where applicable.
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">8. Retention Schedule</h2>
          <ul className="list-disc pl-5 space-y-1">
            <li>Account data — active + 7 years (legal retention).</li>
            <li>Trade documents — 7 years (customs requirement).</li>
            <li>Audit chains — indefinite (immutable).</li>
            <li>Marketing consent logs — until withdrawal + 3 years.</li>
          </ul>
        </section>

        <div className="pt-4 border-t border-slate-100 text-xs text-slate-500">
          Version {version} · Last updated: 2026-10-11 · ORBIT Trust Core
        </div>
      </Card>
    </div>
  );
}