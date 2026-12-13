"use client";
import React, { useState, useEffect, useCallback } from "react";
import { Scale, Lock, RefreshCw, ShieldAlert, AlertTriangle, Info, Search, CheckCircle2, Loader2, X, BookOpen } from "lucide-react";
import { createBrowserClient } from "@supabase/ssr";

interface Cite { type?: string; ref?: string; quote?: string; module?: string; lc_only?: boolean; }
interface Rule { rule_id: string; title: string; docs: string; severity: string; core: boolean; enabled: boolean; desc: string; module?: string; cite?: Cite; executable?: boolean; status?: string; covered_by?: string; validation_logic?: string; }
interface Stats { total: number; active: number; disabled: number; core: number; critical: number; warning: number; }
const MODULES = ["all", "UCP_ISBP", "INCOTERMS", "HS", "CISG", "UNIDROIT", "URC", "URDG", "MC99", "RKC", "CORE", "STANDARD"];

export default function RulesPage() {
  const [rules, setRules] = useState<Rule[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [sev, setSev] = useState<"all" | "critical" | "warning" | "disabled">("all");
  const [mod, setMod] = useState("all");
  const [busy, setBusy] = useState<string | null>(null);
  const [toast, setToast] = useState<any>(null);
  const [detail, setDetail] = useState<Rule | null>(null);
  const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

  const load = useCallback(async () => {
    setLoading(true); setErr("");
    try {
      const supabase = createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
      const { data: { session } } = await supabase.auth.getSession();
      const headers: any = {};
      if (session?.access_token) headers["Authorization"] = "Bearer " + session.access_token;
      const res = await fetch(backendUrl + "/api/rules", { headers });
      if (!res.ok) throw new Error("Backend /api/rules returned " + res.status);
      const d = await res.json();
      setRules(d.rules || []); setStats(d.stats || null);
    } catch (e: any) { setErr(e.message || "Rules load failed"); }
    setLoading(false);
  }, [backendUrl]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (toast) { const t = setTimeout(() => setToast(null), 2500); return () => clearTimeout(t); } }, [toast]);

  const toggle = async (r: Rule) => {
    if (r.core || !r.executable) return;
    setBusy(r.rule_id);
    try {
      const supabase = createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
      const { data: { session } } = await supabase.auth.getSession();
      if (!session?.access_token) throw new Error("Login required to change rules.");
      const res = await fetch(backendUrl + "/api/rules/toggle", { method: "POST", headers: { "Content-Type": "application/json", "Authorization": "Bearer " + session.access_token }, body: JSON.stringify({ rule_id: r.rule_id, enabled: !r.enabled }) });
      if (!res.ok) { const d = await res.json().catch(() => ({})); throw new Error(d.detail || "Toggle failed"); }
      setRules(p => p.map(x => x.rule_id === r.rule_id ? { ...x, enabled: !x.enabled } : x));
      setToast({ message: r.title + (r.enabled ? " disabled" : " enabled"), type: "success" });
    } catch (e: any) { setToast({ message: e.message, type: "error" }); }
    setBusy(null);
  };

  const shown = rules.filter(r => {
    const t = (r.title + " " + r.rule_id + " " + r.desc + " " + (r.cite?.ref || "")).toLowerCase();
    if (q && !t.includes(q.toLowerCase())) return false;
    if (mod !== "all" && (r.module || "CORE") !== mod) return false;
    if (sev === "critical") return r.severity === "critical";
    if (sev === "warning") return r.severity === "warning";
    if (sev === "disabled") return !r.enabled;
    return true;
  });
  const catalogCount = rules.filter(r => r.status === "catalog").length;

  const Stat = ({ label, value, tone }: any) => (
    <div className="rounded-2xl border p-3 sm:p-4 bg-white shadow-sm">
      <p className="text-[10px] sm:text-[11px] font-bold uppercase tracking-wider text-slate-400">{label}</p>
      <p className={"text-xl sm:text-2xl font-black mt-1 " + tone}>{value}</p>
    </div>
  );

  return (
    <div className="p-4 sm:p-8 max-w-6xl mx-auto space-y-5 animate-in fade-in">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-extrabold text-slate-900 flex items-center gap-3"><Scale className="w-7 h-7 text-sky-600" /> Compliance Rules</h1>
          <p className="text-sm text-slate-500 mt-1">ہر rule کے ساتھ کتاب + شق۔ Core rules ہمیشہ ON۔ LC/UCP mode کا toggle AI Docs page پر ہے۔</p>
        </div>
        <button onClick={load} className="self-start p-2.5 bg-white border border-slate-200 rounded-xl hover:bg-slate-50"><RefreshCw className={"w-4 h-4 text-slate-600 " + (loading ? "animate-spin" : "")} /></button>
      </div>
      {stats && (
        <div className="grid grid-cols-2 md:grid-cols-5 gap-2 sm:gap-3">
          <Stat label="Total Rules" value={stats.total} tone="text-slate-900" />
          <Stat label="Active Now" value={stats.active} tone="text-emerald-600" />
          <Stat label="Catalog (gates pending)" value={catalogCount} tone="text-sky-600" />
          <Stat label="Always-On Core" value={stats.core} tone="text-slate-700" />
          <Stat label="Critical-Sev" value={stats.critical} tone="text-rose-500" />
        </div>
      )}
      <div className="flex flex-col gap-2">
        <div className="relative">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search rule, citation, book..." className="w-full pl-9 pr-4 py-2.5 bg-white border border-slate-200 rounded-xl text-sm outline-none focus:border-sky-500" />
        </div>
        <div className="flex gap-2 overflow-x-auto pb-1 [scrollbar-width:thin]">
          {MODULES.map(m => (
            <button key={m} onClick={() => setMod(m)} className={"px-3 py-1.5 rounded-full text-xs font-bold border whitespace-nowrap " + (mod === m ? "bg-slate-900 text-white border-slate-900" : "bg-white text-slate-600 border-slate-200")}>{m === "all" ? "All modules" : m}</button>
          ))}
        </div>
        <div className="flex gap-2">
          {(["all", "critical", "warning", "disabled"] as const).map(f => (
            <button key={f} onClick={() => setSev(f)} className={"px-3 py-1.5 rounded-full text-xs font-bold capitalize border " + (sev === f ? "bg-sky-600 text-white border-sky-600" : "bg-white text-slate-600 border-slate-200")}>{f}</button>
          ))}
        </div>
      </div>
      {err && <div className="p-4 bg-rose-50 border border-rose-200 rounded-xl text-sm font-bold text-rose-700">{err}</div>}
      <div className="space-y-2">
        {loading && <div className="flex items-center justify-center py-16 gap-3 text-sm font-bold text-slate-500"><RefreshCw className="w-5 h-5 animate-spin" /> Loading rules...</div>}
        {shown.map(r => (
          <div key={r.rule_id} className={"flex flex-col sm:flex-row sm:items-center gap-3 p-4 rounded-2xl border bg-white shadow-sm " + (r.enabled ? "border-slate-200" : "border-rose-200 bg-rose-50/40")}>
            <div className="flex items-start gap-3 flex-1 min-w-0">
              <div className={"p-2.5 rounded-xl shrink-0 " + (r.severity === "critical" ? "bg-rose-50" : "bg-amber-50")}>
                {r.severity === "critical" ? <ShieldAlert className="w-5 h-5 text-rose-600" /> : <AlertTriangle className="w-5 h-5 text-amber-600" />}
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2 flex-wrap">
                  <h3 className="text-sm font-bold text-slate-900">{r.title}</h3>
                  {r.core && <span className="px-2 py-0.5 bg-slate-900 text-white text-[10px] font-bold rounded-md flex items-center gap-1"><Lock className="w-3 h-3" /> ALWAYS ON</span>}
                  <span className="px-2 py-0.5 bg-sky-50 text-sky-700 border border-sky-200 text-[10px] font-bold rounded-md">{r.module || "CORE"}</span>
                  {r.status === "catalog" && <span className="px-2 py-0.5 bg-slate-100 text-slate-500 text-[10px] font-bold rounded-md">CATALOG</span>}
                  {r.status === "covered" && <span className="px-2 py-0.5 bg-emerald-50 text-emerald-600 text-[10px] font-bold rounded-md">COVERED by {r.covered_by}</span>}
                  {r.cite?.lc_only && <span className="px-2 py-0.5 bg-indigo-50 text-indigo-600 text-[10px] font-bold rounded-md">LC-ONLY</span>}
                </div>
                <p className="text-xs text-slate-500 mt-0.5 line-clamp-2">{r.desc}</p>
                {r.cite?.ref && <p className="text-[10px] text-slate-400 font-mono mt-1 flex items-center gap-1"><BookOpen className="w-3 h-3" /> [{r.cite.type}] {r.cite.ref}</p>}
              </div>
            </div>
            <div className="flex items-center gap-3 shrink-0 self-end sm:self-center">
              <button onClick={() => setDetail(r)} className="px-3 py-1.5 text-xs font-bold text-sky-700 bg-sky-50 border border-sky-200 rounded-lg hover:bg-sky-100">Detail</button>
              <span className={"text-[11px] font-bold " + (r.enabled ? "text-emerald-600" : "text-rose-500")}>{r.enabled ? "ON" : "OFF"}</span>
              <button onClick={() => toggle(r)} disabled={r.core || !r.executable || busy === r.rule_id}
                className={"relative inline-flex h-7 w-12 items-center rounded-full transition-colors " + (r.core || !r.executable ? "bg-slate-200 cursor-not-allowed" : r.enabled ? "bg-emerald-500" : "bg-rose-400") + (busy === r.rule_id ? " opacity-50" : "")}>
                {busy === r.rule_id ? <Loader2 className="w-4 h-4 text-white animate-spin" /> : <span className={"inline-block h-5 w-5 transform rounded-full bg-white shadow transition-transform " + (r.enabled ? "translate-x-6" : "translate-x-1")} />}
              </button>
            </div>
          </div>
        ))}
        {!loading && shown.length === 0 && <div className="p-10 text-center text-sm text-slate-400 border-2 border-dashed rounded-2xl">No rules matched your filters.</div>}
      </div>

      {detail && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center p-0 sm:p-4 bg-slate-900/60 backdrop-blur-sm" onClick={() => setDetail(null)}>
          <div className="bg-white w-full sm:max-w-lg sm:rounded-2xl rounded-t-2xl max-h-[85vh] overflow-y-auto p-5 space-y-4" onClick={e => e.stopPropagation()}>
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 className="text-lg font-extrabold text-slate-900">{detail.title}</h3>
                <p className="text-xs font-mono text-slate-400 mt-0.5">{detail.rule_id} · {detail.module || "CORE"}</p>
              </div>
              <button onClick={() => setDetail(null)} className="p-2 hover:bg-slate-100 rounded-lg"><X className="w-5 h-5 text-slate-500" /></button>
            </div>
            <div className="p-3 bg-sky-50 border border-sky-200 rounded-xl">
              <p className="text-[10px] font-bold uppercase text-sky-700 mb-1">Legal basis</p>
              <p className="text-sm font-bold text-slate-800">[{detail.cite?.type || "policy"}] {detail.cite?.ref || "Engine policy"}</p>
              {detail.cite?.quote && <p className="text-xs text-slate-600 italic mt-2 leading-5">“{detail.cite.quote}”</p>}
            </div>
            <div>
              <p className="text-[10px] font-bold uppercase text-slate-400 mb-1">What it checks</p>
              <p className="text-sm text-slate-700 leading-6">{detail.desc}</p>
            </div>
            {detail.validation_logic && (
              <div>
                <p className="text-[10px] font-bold uppercase text-slate-400 mb-1">Validation logic</p>
                <p className="text-xs font-mono text-slate-600 bg-slate-50 border rounded-lg p-3 leading-5">{detail.validation_logic}</p>
              </div>
            )}
            <div className="flex items-center gap-2 text-xs text-slate-500">
              <Info className="w-4 h-4" />
              {detail.status === "catalog" ? "یہ قانون catalog میں ہے؛ اس کا gate/parser اگلے phase میں active ہوگا۔" : detail.status === "covered" ? `یہ check پہلے سے ${detail.covered_by} انجام دیتا ہے۔` : "یہ rule ہر scan پر چلتا ہے (سوائے core/disabled کے)۔"}
            </div>
          </div>
        </div>
      )}
      {toast && <div className={"fixed bottom-6 right-6 px-5 py-4 rounded-xl shadow-lg border text-sm font-bold " + (toast.type === "success" ? "bg-emerald-50 border-emerald-200 text-emerald-800" : "bg-rose-50 border-rose-200 text-rose-800")}>{toast.message}</div>}
    </div>
  );
}