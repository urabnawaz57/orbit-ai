"use client";
import React, { useState, useEffect } from "react";
import { ShieldCheck, Search, Activity, Lock, Save, AlertTriangle } from "lucide-react";

const INITIAL_RULES = [
  { id: "R01", name: "Weight Match", category: "UCP 600", severity: "CRITICAL", isActive: true },
  { id: "R03", name: "Presentation Period", category: "UCP 600", severity: "WARNING", isActive: true },
  { id: "R10", name: "OFAC Screening", category: "Sanctions", severity: "CRITICAL", isActive: true },
];

export default function CompliancePage() {
  const [rules, setRules] = useState(INITIAL_RULES);
  const toggle = (id: string) => setRules(p => p.map(r => r.id === id && r.severity !== "CRITICAL" ? { ...r, isActive: !r.isActive } : r));
  return (
    <div className="p-4 sm:p-8 max-w-7xl mx-auto space-y-6">
      <h1 className="text-xl sm:text-2xl font-extrabold">Compliance Hub</h1>
      <div className="bg-white rounded-2xl border overflow-hidden">
        <div className="p-4 border-b flex justify-between items-center"><h3 className="font-bold">The Rule Book</h3><button className="px-4 py-2 bg-sky-600 text-white rounded-xl flex gap-2 text-sm font-bold"><Save className="w-4 h-4" /> Save</button></div>
        <div className="md:hidden divide-y">
          {rules.map(rule => (
            <div key={rule.id} className="p-4 flex justify-between items-center">
              <div><p className="font-bold text-sm">{rule.name}</p><span className={`text-[10px] font-bold px-2 py-0.5 rounded-full border ${rule.severity === 'CRITICAL' ? 'bg-rose-50 text-rose-700' : 'bg-amber-50 text-amber-700'}`}>{rule.severity}</span></div>
              <button onClick={() => toggle(rule.id)} disabled={rule.severity === "CRITICAL"} className={`w-9 h-5 rounded-full relative ${rule.isActive ? "bg-emerald-500" : "bg-slate-300"} ${rule.severity === "CRITICAL" ? "opacity-50" : ""}`}><span className={`absolute top-0.5 w-4 h-4 bg-white rounded-full transition-all ${rule.isActive ? "left-4.5" : "left-0.5"}`} /></button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
