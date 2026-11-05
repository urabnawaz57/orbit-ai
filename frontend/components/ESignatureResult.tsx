// File: frontend/components/ESignatureResult.tsx
// Purpose: Display e-signature result (eIDAS compliance details)
// Version: 1.0.0

"use client";

import { Card, StatusPill } from "@/components/ui/primitives";
import type {
  SignatureResponse,
  SignaturePayload,
  VerifyResponse,
  ESigLevel,
} from "@/lib/esignature-api";
import { levelLabel } from "@/lib/esignature-api";

interface Props {
  signed: SignatureResponse;
  verified: VerifyResponse | null;
}

export default function ESignatureResult({ signed, verified }: Props) {
  const sig: SignaturePayload = signed.signature;

  return (
    <div className="space-y-4">
      {/* Header status */}
      <Card className="p-5">
        <div className="flex items-center justify-between flex-wrap gap-3">
          <div className="flex items-center gap-6">
            <div>
              <div className="text-xs uppercase tracking-wide text-slate-400 font-medium mb-1">
                Level
              </div>
              <StatusPill status={sig.level} className="text-sm px-3 py-1" />
            </div>
            <div>
              <div className="text-xs uppercase tracking-wide text-slate-400 font-medium mb-1">
                eIDAS Compliant
              </div>
              <div className={"text-sm font-semibold " + (signed.eidas_compliant ? "text-emerald-600" : "text-red-600")}>
                {signed.eidas_compliant ? "Yes" : "No"}
              </div>
            </div>
            <div>
              <div className="text-xs uppercase tracking-wide text-slate-400 font-medium mb-1">
                Persisted
              </div>
              <div className={"text-sm font-semibold " + (signed.persisted ? "text-emerald-600" : "text-amber-600")}>
                {signed.persisted ? "Yes" : "Local only"}
              </div>
            </div>
          </div>
        </div>
        <div className="mt-3 text-xs text-slate-500">
          {levelLabel(sig.level as ESigLevel)}
        </div>
      </Card>

      {/* Signature details */}
      <Card className="p-5 space-y-3">
        <div className="text-sm font-semibold text-slate-800">Signature Details</div>
        <KV label="Signer Email" value={sig.signer_email || "—"} />
        <KV label="Signed At" value={sig.signed_at} />
        <KV label="Document Hash (SHA-256)" value={sig.document_hash} mono />
        <KV label="Signature Hash" value={sig.signature_hash} mono />
        {sig.extra && Object.keys(sig.extra).length > 0 && (
          <KV label="Extra" value={JSON.stringify(sig.extra)} mono />
        )}
      </Card>

      {/* Intent text */}
      <Card className="p-5">
        <div className="text-sm font-semibold text-slate-800 mb-2">
          eIDAS / ESIGN Intent
        </div>
        <p className="text-xs text-slate-600 leading-relaxed italic">
          {sig.intent_text}
        </p>
      </Card>

      {/* Audit chain */}
      <Card className="p-5">
        <div className="text-sm font-semibold text-slate-800 mb-3">Audit Chain</div>
        <div className="flex items-center gap-3 mb-3">
          <StatusPill status={signed.audit_valid ? "VERIFIED" : "FAIL"} />
          <span className="text-xs text-slate-500 font-mono">
            {signed.audit_entry.action}
          </span>
        </div>
        <KV label="Entry Hash" value={signed.audit_entry.hash} mono />
        <KV label="Previous Hash" value={signed.audit_entry.previous_hash} mono />
        <KV label="Timestamp" value={signed.audit_entry.timestamp} />
      </Card>

      {/* Verify result */}
      {verified && (
        <Card className={"p-5 " + (verified.ok ? "!border-emerald-200 !bg-emerald-50/50" : "!border-red-200 !bg-red-50/50")}>
          <div className="flex items-center gap-3 mb-2">
            <div className="text-sm font-semibold text-slate-900">
              Independent Verification
            </div>
            <StatusPill status={verified.ok ? "PASS" : "FAIL"} />
          </div>
          <div className="text-xs text-slate-600">
            {verified.ok
              ? "Signature is valid and eIDAS-compliant. Record can be trusted."
              : "Signature validation failed: " + verified.message}
          </div>
        </Card>
      )}
    </div>
  );
}

function KV({
  label,
  value,
  mono = false,
}: {
  label: string;
  value: string;
  mono?: boolean;
}) {
  return (
    <div className="border-b border-slate-100 py-2 flex flex-col sm:flex-row sm:items-start sm:gap-3">
      <div className="text-xs uppercase tracking-wide text-slate-400 font-medium sm:w-48 sm:shrink-0">
        {label}
      </div>
      <div className={"text-xs text-slate-700 break-all " + (mono ? "font-mono" : "")}>
        {value}
      </div>
    </div>
  );
}