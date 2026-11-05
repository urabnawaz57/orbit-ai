// File: frontend/components/LegalAcceptanceCheckbox.tsx
// Purpose: Reusable legal acceptance checkbox (eIDAS SES-level)
// Version: 1.0.0

"use client";

import Link from "next/link";
import { useState } from "react";

import { acceptDocument, type LegalDocumentType } from "@/lib/legal-api";

interface Props {
  userId?: string;
  documentTypes: LegalDocumentType[];
  agreed: boolean;
  onChange: (agreed: boolean) => void;
  onAccepted?: (docType: LegalDocumentType) => void;
  disabled?: boolean;
}

const LABELS: Record<LegalDocumentType, { en: string; path: string }> = {
  terms: { en: "Terms of Service", path: "/legal/terms" },
  privacy: { en: "Privacy Policy", path: "/legal/privacy" },
  ai_disclaimer: { en: "AI Disclaimer", path: "/legal/ai-disclaimer" },
  escrow_agreement: { en: "Escrow Agreement", path: "/legal/escrow-agreement" },
  data_processing: { en: "Data Processing", path: "/legal/data-processing" },
};

export default function LegalAcceptanceCheckbox({
  userId,
  documentTypes,
  agreed,
  onChange,
  onAccepted,
  disabled = false,
}: Props) {
  const [persisting, setPersisting] = useState(false);
  const [persistError, setPersistError] = useState<string | null>(null);

  async function handleChange(checked: boolean) {
    onChange(checked);
    setPersistError(null);
    if (!checked) return;
    if (!userId) return;
    setPersisting(true);
    try {
      for (const dt of documentTypes) {
        await acceptDocument(userId, dt);
        if (onAccepted) onAccepted(dt);
      }
    } catch (err) {
      setPersistError(err instanceof Error ? err.message : String(err));
    } finally {
      setPersisting(false);
    }
  }

  return (
    <div className="space-y-2">
      <label className="flex items-start gap-2 text-xs text-slate-600 cursor-pointer">
        <input
          type="checkbox"
          checked={agreed}
          onChange={(e) => handleChange(e.target.checked)}
          disabled={disabled || persisting}
          className="mt-0.5 w-4 h-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500"
        />
        <span className="leading-relaxed">
          I have read and agree to the{" "}
          {documentTypes.map((dt, idx) => (
            <span key={dt}>
              <Link
                href={LABELS[dt].path}
                target="_blank"
                rel="noopener noreferrer"
                className="text-brand-600 font-medium hover:underline"
              >
                {LABELS[dt].en}
              </Link>
              {idx < documentTypes.length - 1 ? ", " : ""}
            </span>
          ))}
          . I understand this constitutes a legally binding electronic
          signature under the eIDAS Regulation (EU) and the ESIGN Act (US).
        </span>
      </label>
      {persisting && (
        <div className="text-[11px] text-slate-500">
          Recording your acceptance…
        </div>
      )}
      {persistError && (
        <div className="text-[11px] text-red-600">
          Could not record acceptance: {persistError}
        </div>
      )}
    </div>
  );
}