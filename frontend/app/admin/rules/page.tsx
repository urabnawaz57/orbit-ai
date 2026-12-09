"use client";
import React, { useState, useEffect, useCallback } from "react";
import { Scale, Lock, RefreshCw, ShieldAlert, AlertTriangle, Info, Search, CheckCircle2, Loader2 } from "lucide-react";
import { createBrowserClient } from "@supabase/ssr";
interface Rule { rule_id: string; title: string; docs: string; severity: string; core: boolean; enabled: boolean; desc: string; }
interface Stats { total: number; active: number; disabled: number; core: number; critical: number; warning: number; }
export default function RulesPage() {
  const [rules, setRules] = useState<Rule[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState<"all" | "critical" | "warning" | "disabled">("all");
  const [busy, setBusy] = useState<string | null>(null);
  const [toast, setToast] = useState<any>(null);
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
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (toast) { const t = setTimeout(() => setToast(null), 2500); return () => clearTimeout(t); } }, [toast]);
  const toggle = async (r: Rule) => {
    if (r.core) return;
    setBusy(r.rule_id);
    try {
      const supabase = createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
      const { data: { session } } = await supabase.auth.getSession();
      if (!session?.access_token) throw new Error("Login required to change rules.");
      const res = await fetch(backendUrl + "/api/rules/toggle", {
        method: "POST", headers: { "Content-Type": "application/json", "Authorization": "Bearer " + session.access_token },
        body: JSON.stringify({ rule_id: r.rule_id, enabled: !r.enabled }),
      });
      if (!res.ok) { const d = await res.json().catch(() => ({})); throw new Error(d.detail || "Toggle failed"); }
      setRules((p) => p.map((x) => (x.rule_id === r.rule_id ? { ...x, enabled: !x.enabled } : x)));
      setStats((s) => s ? { ...s, active: s.active + (r.enabled ? -1 : 1), disabled: s.disabled + (r.enabled ? 1 : -1) } : s);
      setToast({ message: r.title + (r.enabled ? " disabled for your account" : " enabled for your account"), type: "success" });
    } catch (e: any) { setToast({ message: e.message, type: "error" }); }
    setBusy(null);
  };
  const shown = rules.filter((r) => {
    const t = (r.title + " " + r.rule_id + " " + r.desc).toLowerCase();
    if (q && !t.includes(q.toLowerCase())) return false;
    if (filter === "critical") return r.severity === "critical";
    if (filter === "warning") return r.severity === "warning";
    if (filter === "disabled") return !r.enabled;
    return true;
  });
  const Stat = ({ label, value, tone }: any) => (
    <div className={"rounded-2xl border p-4 bg-white shadow-sm"}>
      <p className="text-[11px] font-bold uppercase tracking-wider text-slate-400">{label}</p>
      <p className={"text-2xl font-black mt-1 " + tone}>{value}</p>
    </div>
  );
  return (
    <div className="p-4 sm:p-8 max-w-6xl mx-auto space-y-6 animate-in fade-in">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-extrabold text-slate-900 flex items-center gap-3"><Scale className="w-7 h-7 text-sky-600" /> Compliance Rules</h1>
          <p className="text-sm text-slate-500 mt-1">Each rule can be enabled or disabled for your own account. Core rules always stay on.</p>
        </div>
        <button onClick={load} className="p-2.5 bg-white border border-slate-200 rounded-xl hover:bg-slate-50"><RefreshCw className={"w-4 h-4 text-slate-600 " + (loading ? "animate-spin" : "")} /></button>
      </div>
      {stats && (
        <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
          <Stat label="Total Rules" value={stats.total} tone="text-slate-900" />
          <Stat label="Active Now" value={stats.active} tone="text-emerald-600" />
          <Stat label="Disabled (You)" value={stats.disabled} tone="text-rose-600" />
          <Stat label="Always-On Core" value={stats.core} tone="text-slate-700" />
          <Stat label="Critical-Sev" value={stats.critical} tone="text-rose-500" />
        </div>
      )}
      <div className="flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search rules..." className="w-full pl-9 pr-4 py-2.5 bg-white border border-slate-200 rounded-xl text-sm outline-none focus:border-sky-500" />
        </div>
        <div className="flex gap-2">
          {(["all", "critical", "warning", "disabled"] as const).map((f) => (
            <button key={f} onClick={() => setFilter(f)} className={"px-3.5 py-2.5 rounded-xl text-xs font-bold capitalize border " + (filter === f ? "bg-slate-900 text-white border-slate-900" : "bg-white text-slate-600 border-slate-200")}>{f}</button>
          ))}
        </div>
      </div>
      {err && <div className="p-4 bg-rose-50 border border-rose-200 rounded-xl text-sm font-bold text-rose-700">{err} - restart the backend and verify /api/rules.</div>}
      <div className="space-y-2">
        {loading && (<div className="flex items-center justify-center py-16 gap-3 text-sm font-bold text-slate-500"><RefreshCw className="w-5 h-5 animate-spin" /> Loading rules...</div>)}
        {shown.map((r) => (
          <div key={r.rule_id} className={"flex items-center gap-4 p-4 rounded-2xl border bg-white shadow-sm transition-all " + (r.enabled ? "border-slate-200" : "border-rose-200 bg-rose-50/40")}>
            <div className={"p-2.5 rounded-xl shrink-0 " + (r.severity === "critical" ? "bg-rose-50" : r.severity === "warning" ? "bg-amber-50" : "bg-sky-50")}>
              {r.severity === "critical" ? <ShieldAlert className="w-5 h-5 text-rose-600" /> : r.severity === "warning" ? <AlertTriangle className="w-5 h-5 text-amber-600" /> : <Info className="w-5 h-5 text-sky-600" />}
            </div>
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h3 className="text-sm font-bold text-slate-900">{r.title}</h3>
                {r.core && <span className="px-2 py-0.5 bg-slate-900 text-white text-[10px] font-bold rounded-md flex items-center gap-1"><Lock className="w-3 h-3" /> ALWAYS ON</span>}
                {r.severity === "critical" && <span className="px-2 py-0.5 bg-rose-50 text-rose-600 border border-rose-200 text-[10px] font-bold rounded-md">CRITICAL FAIL</span>}
                {r.severity === "warning" && <span className="px-2 py-0.5 bg-amber-50 text-amber-700 border border-amber-200 text-[10px] font-bold rounded-md">WARNING</span>}
              </div>
              <p className="text-xs text-slate-500 mt-0.5 truncate">{r.desc}</p>
              <div className="flex gap-1.5 mt-1.5">{r.docs.split("+").map((d) => <span key={d} className="px-1.5 py-0.5 bg-slate-100 text-slate-500 text-[10px] font-mono font-bold rounded">{d}</span>)}</div>
            </div>
            <div className="flex items-center gap-3 shrink-0">
              <span className={"text-[11px] font-bold " + (r.enabled ? "text-emerald-600" : "text-rose-500")}>{r.enabled ? "ON" : "OFF"}</span>
              <button onClick={() => toggle(r)} disabled={r.core || busy === r.rule_id}
                title={r.core ? "Core rule - always on" : r.enabled ? "Disable" : "Enable"}
                className={"relative inline-flex h-7 w-12 items-center rounded-full transition-colors " + (r.core ? "bg-slate-200 cursor-not-allowed" : r.enabled ? "bg-emerald-500" : "bg-rose-400") + (busy === r.rule_id ? " opacity-50" : "")}>
                {busy === r.rule_id ? <Loader2 className="w-4 h-4 text-white animate-spin" /> : <span className={"inline-block h-5 w-5 transform rounded-full bg-white shadow transition-transform " + (r.enabled ? "translate-x-6" : "translate-x-1")} />}
              </button>
            </div>
          </div>
        ))}
        {!loading && shown.length === 0 && <div className="p-10 text-center text-sm text-slate-400 border-2 border-dashed rounded-2xl">No rules matched your filters.</div>}
      </div>
      {toast && <div className={"fixed bottom-6 right-6 px-5 py-4 rounded-xl shadow-lg border text-sm font-bold " + (toast.type === "success" ? "bg-emerald-50 border-emerald-200 text-emerald-800" : "bg-rose-50 border-rose-200 text-rose-800")}>{toast.message}</div>}
    </div>
  );
}
