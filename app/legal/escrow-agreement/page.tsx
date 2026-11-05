// File: frontend/app/legal/escrow-agreement/page.tsx
// Purpose: SafePay Escrow Agreement
// Version: 1.0.0

"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Card, SectionHeading, StatusPill, Spinner } from "@/components/ui/primitives";
import { getVersions } from "@/lib/legal-api";

function IconLock() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <rect x="3" y="11" width="18" height="11" rx="2" ry="2" />
      <path d="M7 11V7a5 5 0 0 1 10 0v4" />
    </svg>
  );
}

export default function EscrowPage() {
  const [version, setVersion] = useState("1.0.0");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      try {
        const v = await getVersions();
        setVersion(v.escrow_agreement || "1.0.0");
      } catch { /* default */ } finally { setLoading(false); }
    })();
  }, []);

  return (
    <div className="max-w-3xl mx-auto px-4 sm:px-6 py-10">
      <Link href="/legal" className="text-sm text-brand-600 hover:underline">
        ← All Legal Documents
      </Link>

      <SectionHeading
        icon={<IconLock />}
        title="SafePay Escrow Agreement"
        subtitle="Funds held in middle, released only on verified delivery."
        actions={loading ? <Spinner size={14} /> : <StatusPill status={"v" + version} />}
      />

      <Card className="p-6 sm:p-8 space-y-6 text-sm text-slate-700 leading-relaxed">
        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">1. Escrow Relationship</h2>
          <p>
            ORBIT acts as a neutral escrow agent between Buyer and Seller for
            the purpose of facilitating secure B2B trade. Funds are held in
            a segregated account and are not ORBIT&apos;s property.
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">2. Escrow Lifecycle</h2>
          <ol className="list-decimal pl-5 space-y-1">
            <li><strong>Created</strong> — trade initiated by buyer.</li>
            <li><strong>Accepted</strong> — seller agrees to terms.</li>
            <li><strong>Funded</strong> — buyer deposits funds into escrow.</li>
            <li><strong>Shipped</strong> — seller ships with tracking.</li>
            <li><strong>Delivered</strong> — buyer confirms receipt.</li>
            <li><strong>Released</strong> — funds released to seller (minus fee).</li>
          </ol>
          <p className="mt-2">
            Disputed or Cancelled states may occur at any point before
            release and follow the dispute resolution procedure below.
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">3. Release Conditions</h2>
          <ul className="list-disc pl-5 space-y-1">
            <li>Buyer confirms delivery in platform.</li>
            <li><strong>Auto-release after 14 days</strong> if no dispute is raised.</li>
            <li>Admin override after dispute investigation.</li>
          </ul>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">4. Refund Conditions</h2>
          <ul className="list-disc pl-5 space-y-1">
            <li>Seller fails to ship within agreed timeline.</li>
            <li>Buyer raises a valid dispute and admin rules in buyer&apos;s favor.</li>
            <li><strong>Auto-refund after 7 days</strong> if seller does not accept the trade.</li>
          </ul>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">5. Platform Fee</h2>
          <p>
            A platform fee of <strong>0.30%</strong> (30 basis points) is
            deducted from the released amount. Fee is disclosed at trade
            creation and visible in the receipt.
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">6. Dispute Resolution</h2>
          <ol className="list-decimal pl-5 space-y-1">
            <li>Either party raises a dispute with category and evidence.</li>
            <li>Both parties may upload supporting documents.</li>
            <li>ORBIT admin reviews within 5 business days.</li>
            <li>Decision: release to seller, refund to buyer, or split.</li>
            <li>All actions recorded in SHA-256 audit chain.</li>
          </ol>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">7. Compliance Gate</h2>
          <p>
            Before escrow can be funded, AI Docs and Compliance checks must
            pass. If Compliance result is <strong>BLOCKED</strong> (sanctions
            match, embargoed country), escrow cannot proceed and funds are
            returned to buyer.
          </p>
        </section>

        <section>
          <h2 className="text-base font-semibold text-slate-900 mb-2">8. Currency</h2>
          <p>
            Supported currencies: USD, PKR, AED, EUR, GBP, SAR, and other
            ISO 4217 codes. All internal amounts are stored as integer cents
            to avoid floating-point errors.
          </p>
        </section>

        <div className="pt-4 border-t border-slate-100 text-xs text-slate-500">
          Version {version} · Last updated: 2026-10-11 · ORBIT Trust Core
        </div>
      </Card>
    </div>
  );
}