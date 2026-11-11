// File: frontend/components/ExtractionPanel.tsx
// Purpose: Side-by-side extraction with highlighting + edit
// Version: 3.0.0

"use client";

import { useState } from "react";

export interface FieldValue {
  value: string;
  confidence: number;
  overridden?: boolean;
  anchor?: { line: number; char: number; exact_match: boolean };
}

export interface DocumentExtraction {
  [docType: string]: {
    [field: string]: FieldValue;
  };
}

interface Props {
  extracted: DocumentExtraction;
  analysisId: string;
  onOverride?: (document: string, field: string, oldValue: string, newValue: string) => void;
}

const FIELD_LABELS: Record<string, string> = {
  invoice_number: "Invoice #", invoice_date: "Invoice Date",
  seller_name: "Seller", buyer_name: "Buyer", consignee: "Consignee",
  amount: "Total Amount", currency: "Currency", hs_code: "HS Code",
  quantity: "Quantity", unit_price: "Unit Price",
  gross_weight: "Gross Weight", net_weight: "Net Weight",
  number_of_packages: "Packages", volume_cbm: "Volume (CBM)",
  port_of_loading: "Port of Loading", port_of_discharge: "Port of Discharge",
  vessel_name: "Vessel", voyage_number: "Voyage", bl_number: "B/L Number",
  container_number: "Container", incoterms: "Incoterms",
  payment_terms: "Payment Terms", po_number: "PO #",
  lc_number: "L/C #", country_of_origin: "Country of Origin",
  goods_description: "Goods Description", bank_name: "Bank",
  iban: "IBAN", swift_code: "SWIFT", tax_id: "Tax ID",
  shipping_marks: "Shipping Marks",
};

function labelFor(field: string): string {
  return FIELD_LABELS[field] || field.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function confidenceColor(conf: number, overridden?: boolean): string {
  if (overridden) return "bg-sky-50 border-sky-300 text-sky-900";
  if (conf >= 0.9) return "bg-emerald-50 border-emerald-200";
  if (conf >= 0.8) return "bg-amber-50 border-amber-200";
  if (fv?.anchor?.status === "UNKNOWN") return "bg-amber-50 border-amber-200";
  if (fv?.anchor?.status === "UNKNOWN") return "bg-amber-50 border-amber-200";
  return "bg-rose-50 border-rose-200";
}

function confidenceDot(conf: number, overridden?: boolean): string {
  if (overridden) return "bg-sky-500";
  if (conf >= 0.9) return "bg-emerald-500";
  if (conf >= 0.8) return "bg-amber-500";
  return "bg-rose-500";
}

export default function ExtractionPanel({ extracted, analysisId, onOverride }: Props) {
  const [editing, setEditing] = useState<{ doc: string; field: string } | null>(null);
  const [editValue, setEditValue] = useState("");
  const [showAllFields, setShowAllFields] = useState(false);

  const docs = Object.keys(extracted || {});
  if (docs.length === 0) {
    return <div className="text-center py-12 text-slate-400">No fields extracted</div>;
  }

  const startEdit = (doc: string, field: string, currentValue: string) => {
    setEditing({ doc, field });
    setEditValue(currentValue);
  };

  const saveEdit = async () => {
    if (!editing || !editValue.trim()) return;
    const { doc, field } = editing;
    try {
      const BACKEND = process.env.NEXT_PUBLIC_API_URL || "https://orbit-ai-2j6f.onrender.com";
      await fetch(BACKEND + "/api/ai-trade-integration/override", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ analysis_id: analysisId, document: doc, field: field, new_value: editValue.trim(), user_id: "web-user" }),
      });
      if (onOverride) onOverride(doc, field, extracted[doc][field].value, editValue.trim());
      setEditing(null);
      setEditValue("");
      alert("Field manually corrected by user.");
    } catch (e) {
      console.error("override failed", e);
    }
  };

  return (
    <div className="space-y-6">
      {docs.map((doc) => {
        const fields = extracted[doc] || {};
        const fieldKeys = Object.keys(fields).filter(k => !k.startsWith("_") && k !== "doc_type");
        const visibleKeys = showAllFields ? fieldKeys : fieldKeys.slice(0, 5);

        return (
          <div key={doc} className="bg-white border border-slate-200 rounded-2xl overflow-hidden">
            <div className="bg-slate-50 px-5 py-3 border-b border-slate-200 flex items-center justify-between">
              <h3 className="font-semibold text-slate-900 text-sm capitalize">{doc.replace(/_/g, " ")}</h3>
              <span className="text-xs text-slate-500">{fieldKeys.length} fields extracted</span>
            </div>
            <div className="divide-y divide-slate-100">
              {visibleKeys.map((field) => {
                const fv = fields[field];
                const isEditing = editing?.doc === doc && editing?.field === field;
                return (
                  <div key={field} className={"px-5 py-3 flex items-start gap-4 border-l-4 " + confidenceColor(fv.confidence, fv.overridden)}>
                    <div className="flex-shrink-0 w-4 h-4 mt-1">
                      <span className={"block w-3 h-3 rounded-full " + confidenceDot(fv.confidence, fv.overridden)} />
                    </div>
                    <div className="flex-shrink-0 w-40">
                      <div className="text-xs font-medium text-slate-600">{labelFor(field)}</div>
                      <div className="text-[10px] text-slate-400 mt-0.5 flex items-center gap-1">
                        {fv.overridden ? <span className="text-sky-600 font-bold">HUMAN VERIFIED</span> : (
                          <>
                            {Math.round((fv.confidence || 0) * 100)}%
                            {fv.anchor?.exact_match && <span title="Found exactly in document text">🛡️</span>}
                          </>
                        )}
                      </div>
                    </div>
                    <div className="flex-1 min-w-0">
                      {isEditing ? (
                        <div className="flex items-center gap-2">
                          <input type="text" value={editValue} onChange={(e) => setEditValue(e.target.value)} className="flex-1 px-3 py-1.5 text-sm border border-sky-300 rounded-lg outline-none focus:ring-2 focus:ring-sky-200" autoFocus />
                          <button onClick={saveEdit} className="px-3 py-1.5 bg-sky-600 text-white text-xs font-medium rounded-lg hover:bg-sky-700">Save</button>
                          <button onClick={() => setEditing(null)} className="px-3 py-1.5 bg-slate-100 text-slate-600 text-xs font-medium rounded-lg hover:bg-slate-200">Cancel</button>
                        </div>
                      ) : (
                        <div className="flex items-center justify-between gap-3">
                          <span className="text-sm text-slate-900 break-all">{fv.value}</span>
                          <button onClick={() => startEdit(doc, field, fv.value)} className="flex-shrink-0 p-1.5 text-slate-400 hover:text-sky-600 hover:bg-sky-50 rounded-md" title="Edit field">
                            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7" /><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z" /></svg>
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
            {fieldKeys.length > 5 && (
              <div className="text-center py-3 bg-slate-50 border-t border-slate-100">
                <button onClick={() => setShowAllFields(!showAllFields)} className="text-sm font-medium text-sky-600 hover:text-sky-700">
                  {showAllFields ? "Show Less" : "View all " + fieldKeys.length + " extracted fields"}
                </button>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
