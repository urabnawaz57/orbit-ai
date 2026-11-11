"use client";

import React, { useState, useMemo, useEffect } from "react";
import { ShieldCheck, Database, Search, Activity, Globe, AlertTriangle, Lock, Save, Loader2, CheckCircle2 } from "lucide-react";

// --- STRICT TYPES ---
type RuleCategory = "UCP 600" | "Sanctions" | "Customs" | "Semantic";
type RuleSeverity = "CRITICAL" | "WARNING";
type HealthStatus = "Checking..." | "Active" | "Failed";

interface Rule {
  id: string;
  name: string;
  category: RuleCategory;
  severity: RuleSeverity;
  isActive: boolean;
}

interface DataSource {
  id: string;
  name: string;
  description: string;
  metric: string;
  metricLabel: string;
  icon: React.ElementType;
  iconBg: string;
  iconColor: string;
}

interface ToastState {
  message: string;
  type: "success" | "error";
}

// --- DUMMY DATA: 20 DETERMINISTIC RULES ---
const INITIAL_RULES: Rule[] = [
  { id: "R01", name: "Weight Match (Invoice vs PL vs B/L)", category: "UCP 600", severity: "CRITICAL", isActive: true },
  { id: "R02", name: "Date Hierarchy (B/L ≥ Invoice)", category: "UCP 600", severity: "CRITICAL", isActive: true },
  { id: "R03", name: "Presentation Period (≤ 21 days)", category: "UCP 600", severity: "WARNING", isActive: true },
  { id: "R04", name: "Seal Number Exact Match", category: "Customs", severity: "CRITICAL", isActive: true },
  { id: "R05", name: "Incoterms Trap (CIF/FOB Freight)", category: "UCP 600", severity: "CRITICAL", isActive: true },
  { id: "R06", name: "Transshipment Route Check", category: "Sanctions", severity: "CRITICAL", isActive: true },
  { id: "R07", name: "Material Mismatch (Cotton vs Poly)", category: "Semantic", severity: "WARNING", isActive: true },
  { id: "R08", name: "HS Code Format (≥ 6 digits)", category: "Customs", severity: "CRITICAL", isActive: true },
  { id: "R09", name: "HS Semantic Match (Bed Sheet → 6302)", category: "Semantic", severity: "WARNING", isActive: true },
  { id: "R10", name: "OFAC / UN Sanctions Screening", category: "Sanctions", severity: "CRITICAL", isActive: true },
  { id: "R11", name: "PEP Screening (Minister, President)", category: "Sanctions", severity: "WARNING", isActive: true },
  { id: "R12", name: "FATF Blacklist Country Check", category: "Sanctions", severity: "CRITICAL", isActive: true },
  { id: "R13", name: "GCC Arabic Description Required", category: "Customs", severity: "WARNING", isActive: true },
  { id: "R14", name: "EU VAT Format (2 letters + 9 digits)", category: "Customs", severity: "WARNING", isActive: true },
  { id: "R15", name: "EU EORI (15 chars)", category: "Customs", severity: "WARNING", isActive: true },
  { id: "R16", name: "US Currency (Must be USD)", category: "Customs", severity: "WARNING", isActive: true },
  { id: "R17", name: "US De Minimis (Value < $800)", category: "Customs", severity: "WARNING", isActive: true },
  { id: "R18", name: "US ISF Reference Check", category: "Customs", severity: "WARNING", isActive: true },
  { id: "R19", name: "CIF Insurance Mandatory", category: "UCP 600", severity: "CRITICAL", isActive: true },
  { id: "R20", name: "Document Type Validation (Invoice ≠ B/L)", category: "Semantic", severity: "CRITICAL", isActive: true },
];

const DATA_SOURCES: DataSource[] = [
  { id: "ofac", name: "OFAC / UN Sanctions List", description: "Global restricted entities & vessels", metric: "50,000+", metricLabel: "Records", icon: ShieldCheck, iconBg: "bg-emerald-50", iconColor: "text-emerald-600" },
  { id: "fatf", name: "FATF High-Risk Countries", description: "Updated in real-time", metric: "Today", metricLabel: "Last Updated", icon: Globe, iconBg: "bg-sky-50", iconColor: "text-sky-600" },
  { id: "hs", name: "HS Code Database", description: "Global harmonized tariff system", metric: "10,000+", metricLabel: "Records", icon: Database, iconBg: "bg-indigo-50", iconColor: "text-indigo-600" },
];

export default function CompliancePage() {
  const [rules, setRules] = useState<Rule[]>(INITIAL_RULES);
  const [searchQuery, setSearchQuery] = useState("");
  const [isSaving, setIsSaving] = useState(false);
  const [toast, setToast] = useState<ToastState | null>(null);
  const [dataHealth, setDataHealth] = useState<Record<string, HealthStatus>>({ ofac: "Checking...", fatf: "Checking...", hs: "Checking..." });

  useEffect(() => {
    const timer = setTimeout(() => { setDataHealth({ ofac: "Active", fatf: "Active", hs: "Active" }); }, 1500);
    return () => clearTimeout(timer);
  }, []);

  useEffect(() => {
    setRules((prev) => prev.map((rule) => (rule.severity === "CRITICAL" ? { ...rule, isActive: true } : rule)));
  }, []);

  useEffect(() => {
    if (toast) { const t = setTimeout(() => setToast(null), 2500); return () => clearTimeout(t); }
  }, [toast]);

  const handleToggleRule = (id: string) => {
    setRules((prev) => prev.map((rule) => {
      if (rule.id !== id) return rule;
      if (rule.severity === "CRITICAL") return rule;
      return { ...rule, isActive: !rule.isActive };
    }));
  };

  const handleSaveConfiguration = async () => {
    setIsSaving(true);
    await new Promise((r) => setTimeout(r, 1000));
    setIsSaving(false);
    setToast({ message: "Rule configuration saved successfully!", type: "success" });
  };

  const filteredRules = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return rules;
    return rules.filter((r) => r.name.toLowerCase().includes(q) || r.category.toLowerCase().includes(q) || r.id.toLowerCase().includes(q));
  }, [rules, searchQuery]);

  const activeCount = rules.filter((r) => r.isActive).length;

  const getCategoryBadge = (category: RuleCategory) => {
    switch (category) {
      case "UCP 600": return "bg-sky-50 text-sky-700 border-sky-200";
      case "Sanctions": return "bg-rose-50 text-rose-700 border-rose-200";
      case "Customs": return "bg-amber-50 text-amber-700 border-amber-200";
      case "Semantic": return "bg-indigo-50 text-indigo-700 border-indigo-200";
    }
  };

  const getSeverityBadge = (severity: RuleSeverity) => {
    return severity === "CRITICAL" ? "bg-rose-50 text-rose-700 border-rose-200" : "bg-amber-50 text-amber-700 border-amber-200";
  };

  const renderHealthBadge = (status: HealthStatus) => {
    switch (status) {
      case "Active": return (<span className="inline-flex items-center gap-1.5 px-2 py-0.5 sm:px-2.5 sm:py-1 rounded-full bg-emerald-50 text-emerald-700 text-[9px] sm:text-[10px] font-bold uppercase tracking-wider border border-emerald-200"><span className="w-1.5 h-1.5 bg-emerald-500 rounded-full animate-pulse"></span>{status}</span>);
      case "Checking...": return (<span className="inline-flex items-center gap-1.5 px-2 py-0.5 sm:px-2.5 sm:py-1 rounded-full bg-amber-50 text-amber-700 text-[9px] sm:text-[10px] font-bold uppercase tracking-wider border border-amber-200"><span className="w-1.5 h-1.5 bg-amber-500 rounded-full animate-pulse"></span>{status}</span>);
      case "Failed": return (<span className="inline-flex items-center gap-1.5 px-2 py-0.5 sm:px-2.5 sm:py-1 rounded-full bg-rose-50 text-rose-700 text-[9px] sm:text-[10px] font-bold uppercase tracking-wider border border-rose-200"><span className="w-1.5 h-1.5 bg-rose-500 rounded-full animate-pulse"></span>{status}</span>);
    }
  };

  // Helper for Toggle Switch rendering to avoid duplicating code
  const ToggleSwitch = ({ rule }: { rule: Rule }) => {
    const isLocked = rule.severity === "CRITICAL";
    return (
      <button onClick={() => handleToggleRule(rule.id)} disabled={isLocked} role="switch" aria-checked={rule.isActive}
        aria-label={isLocked ? "Critical legal rules cannot be disabled." : `Toggle ${rule.name}`}
        title={isLocked ? "Critical legal rules cannot be disabled." : `Toggle ${rule.name}`}
        className={`relative inline-flex h-5 w-9 sm:h-6 sm:w-11 shrink-0 rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none focus:ring-2 focus:ring-sky-500 focus:ring-offset-2 ${isLocked ? "opacity-50 cursor-not-allowed bg-emerald-600" : rule.isActive ? "cursor-pointer bg-emerald-600" : "cursor-pointer bg-slate-300"}`}>
        <span aria-hidden="true" className={`pointer-events-none inline-block h-4 w-4 sm:h-5 sm:w-5 transform rounded-full bg-white shadow ring-0 transition duration-200 ease-in-out ${rule.isActive ? "translate-x-4 sm:translate-x-5" : "translate-x-0"}`} />
      </button>
    );
  };

  return (
    <div className="p-4 sm:p-8 max-w-7xl mx-auto space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      
      {/* Header section */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-xl sm:text-2xl font-extrabold text-slate-900 tracking-tight">Compliance Hub</h1>
          <p className="text-xs sm:text-sm text-slate-500 mt-1">Monitor live sanctions data and manage the deterministic rule engine.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2 sm:gap-3">
          <div className="flex items-center gap-1.5 px-3 py-1.5 sm:px-4 sm:py-2 bg-emerald-50 border border-emerald-200 rounded-xl">
            <Activity className="w-3.5 h-3.5 sm:w-4 sm:h-4 text-emerald-600" />
            <span className="text-[10px] sm:text-xs font-bold text-emerald-700">{activeCount} / {rules.length} Rules Active</span>
          </div>
          <button onClick={handleSaveConfiguration} disabled={isSaving} className="flex items-center gap-1.5 px-3 py-1.5 sm:px-5 sm:py-2 bg-sky-600 hover:bg-sky-700 disabled:bg-sky-400 disabled:cursor-not-allowed text-white font-bold text-[10px] sm:text-sm rounded-xl transition-colors shadow-sm">
            {isSaving ? (<><Loader2 className="w-3 h-3 sm:w-4 sm:h-4 animate-spin" /> Saving...</>) : (<><Save className="w-3 h-3 sm:w-4 sm:h-4" /> Save Config</>)}
          </button>
        </div>
      </div>

      {/* Data Health Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 sm:gap-6">
        {DATA_SOURCES.map((source) => {
          const status = dataHealth[source.id] ?? "Checking...";
          return (
            <div key={source.id} className="bg-white p-4 sm:p-6 rounded-2xl border border-slate-200 shadow-sm flex flex-col gap-3 sm:gap-4">
              <div className="flex justify-between items-start">
                <div className={`p-2 sm:p-3 rounded-xl ${source.iconBg} ${source.iconColor}`}><source.icon className="w-4 h-4 sm:w-5 sm:h-5" /></div>
                {renderHealthBadge(status)}
              </div>
              <div>
                <h3 className="text-xs sm:text-sm font-bold text-slate-800">{source.name}</h3>
                <p className="text-[10px] sm:text-xs text-slate-500 mt-0.5">{source.description}</p>
              </div>
              <div className="pt-3 border-t border-slate-100 flex items-center justify-between mt-auto">
                <span className="text-[9px] sm:text-[10px] font-bold uppercase tracking-wider text-slate-400">{source.metricLabel}</span>
                <span className="text-base sm:text-lg font-black text-slate-900">{source.metric}</span>
              </div>
            </div>
          );
        })}
      </div>

      {/* Rule Book Container */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
        
        {/* Search & Title */}
        <div className="p-4 sm:p-6 border-b border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h3 className="text-base sm:text-lg font-bold text-slate-900">The Rule Book</h3>
            <p className="text-[10px] sm:text-sm text-slate-500 mt-0.5">20 deterministic UCP 600 + fraud-trap rules.</p>
          </div>
          <div className="relative w-full sm:w-72">
            <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none"><Search className="w-3.5 h-3.5 sm:w-4 sm:h-4 text-slate-400" /></div>
            <input type="text" placeholder="Search rules..." value={searchQuery} onChange={(e) => setSearchQuery(e.target.value)} aria-label="Search compliance rules" className="w-full pl-9 sm:pl-10 pr-3 sm:pr-4 py-2 border border-slate-200 rounded-xl text-xs sm:text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 transition-all" />
          </div>
        </div>

        {/* DESKTOP VIEW (TABLE) - Hidden on mobile */}
        <div className="hidden md:block overflow-x-auto">
          <table className="w-full text-left text-sm whitespace-nowrap">
            <thead className="bg-slate-50 border-b border-slate-200 text-slate-500">
              <tr><th className="px-6 py-4 font-semibold">Rule</th><th className="px-6 py-4 font-semibold">Category</th><th className="px-6 py-4 font-semibold">Severity</th><th className="px-6 py-4 font-semibold text-right">Status</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filteredRules.length === 0 ? (
                <tr><td colSpan={4} className="px-6 py-12 text-center text-slate-400">
                  <div className="flex flex-col items-center justify-center">
                    <Search className="w-10 h-10 mb-3 opacity-20" />
                    <p className="text-sm font-medium">No rules match your search.</p>
                  </div>
                </td></tr>
              ) : (
                filteredRules.map((rule) => {
                  const isLocked = rule.severity === "CRITICAL";
                  return (
                    <tr key={rule.id} className="hover:bg-slate-50/50 transition-colors">
                      <td className="px-6 py-4">
                        <div className="flex items-center gap-3">
                          <div className={`p-2 rounded-lg ${isLocked ? "bg-rose-50 text-rose-600" : rule.isActive ? "bg-emerald-50 text-emerald-600" : "bg-slate-100 text-slate-400"}`}>
                            {isLocked ? (<Lock className="w-4 h-4" />) : (<AlertTriangle className="w-4 h-4" />)}
                          </div>
                          <div>
                            <p className="font-semibold text-slate-800">{rule.name}</p>
                            <p className="text-[11px] font-mono text-slate-400 mt-0.5">{rule.id}</p>
                          </div>
                        </div>
                      </td>
                      <td className="px-6 py-4"><span className={`inline-flex items-center px-2.5 py-1 rounded-full text-[10px] font-bold uppercase tracking-wider border ${getCategoryBadge(rule.category)}`}>{rule.category}</span></td>
                      <td className="px-6 py-4"><span className={`inline-flex items-center px-2.5 py-1 rounded-full text-[10px] font-bold uppercase tracking-wider border ${getSeverityBadge(rule.severity)}`}>{rule.severity}</span></td>
                      <td className="px-6 py-4 text-right"><ToggleSwitch rule={rule} /></td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* MOBILE VIEW (CARDS) - Hidden on desktop */}
        <div className="md:hidden divide-y divide-slate-100">
          {filteredRules.length === 0 ? (
            <div className="px-6 py-12 text-center text-slate-400">
              <Search className="w-8 h-8 mb-2 mx-auto opacity-20" />
              <p className="text-xs font-medium">No rules match your search.</p>
            </div>
          ) : (
            filteredRules.map((rule) => {
              const isLocked = rule.severity === "CRITICAL";
              return (
                <div key={rule.id} className="p-4 flex flex-col gap-3 hover:bg-slate-50/50 transition-colors">
                  {/* Top Row: Icon, Name, Toggle */}
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-start gap-2.5">
                      <div className={`p-1.5 rounded-md mt-0.5 shrink-0 ${isLocked ? "bg-rose-50 text-rose-600" : rule.isActive ? "bg-emerald-50 text-emerald-600" : "bg-slate-100 text-slate-400"}`}>
                        {isLocked ? (<Lock className="w-3.5 h-3.5" />) : (<AlertTriangle className="w-3.5 h-3.5" />)}
                      </div>
                      <div>
                        <p className="font-semibold text-xs text-slate-800 leading-snug">{rule.name}</p>
                        <p className="text-[10px] font-mono text-slate-400 mt-1">{rule.id}</p>
                      </div>
                    </div>
                    <ToggleSwitch rule={rule} />
                  </div>
                  
                  {/* Bottom Row: Badges */}
                  <div className="flex items-center gap-2 pl-8">
                    <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[9px] font-bold uppercase tracking-wider border ${getCategoryBadge(rule.category)}`}>{rule.category}</span>
                    <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[9px] font-bold uppercase tracking-wider border ${getSeverityBadge(rule.severity)}`}>{rule.severity}</span>
                  </div>
                </div>
              );
            })
          )}
        </div>

        {/* Footer */}
        <div className="p-3 sm:p-4 bg-slate-50 border-t border-slate-200 flex flex-col sm:flex-row items-center justify-between text-[10px] sm:text-xs text-slate-500 gap-2">
          <span>Showing <span className="font-bold text-slate-700">{filteredRules.length}</span> of <span className="font-bold text-slate-700">{rules.length}</span> rules</span>
          <span className="flex items-center gap-1.5"><ShieldCheck className="w-3 h-3 sm:w-3.5 sm:h-3.5 text-emerald-500" /> Auto-synced with UCP 600</span>
        </div>
      </div>

      {toast && (
        <div className={`fixed bottom-4 right-4 sm:bottom-6 sm:right-6 flex items-center gap-2 sm:gap-3 px-3 py-2 sm:px-5 sm:py-4 rounded-xl shadow-lg border animate-in slide-in-from-bottom-5 z-[60] ${toast.type === "success" ? "bg-emerald-50 border-emerald-200 text-emerald-800" : "bg-rose-50 border-rose-200 text-rose-800"}`}>
          {toast.type === "success" ? <CheckCircle2 className="w-4 h-4 sm:w-5 sm:h-5 text-emerald-600" /> : <AlertTriangle className="w-4 h-4 sm:w-5 sm:h-5 text-rose-600" />}
          <p className="text-[10px] sm:text-sm font-bold">{toast.message}</p>
        </div>
      )}
    </div>
  );
}
