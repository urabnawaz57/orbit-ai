"use client";
import React, { useState, useEffect, useCallback } from "react";
import { Scale, Lock, RefreshCw, ShieldAlert, AlertTriangle, Search, Loader2, X, BookOpen, Library } from "lucide-react";
import { createBrowserClient } from "@supabase/ssr";

interface Cite { type?: string; ref?: string; quote?: string; module?: string; lc_only?: boolean; }
interface Rule {
  rule_id: string; title: string; docs: string; severity: string;
  core: boolean; locked?: boolean; enabled: boolean; desc: string; module?: string;
  cite?: Cite; executable?: boolean; status?: string; covered_by?: string;
  validation_logic?: string; gate?: string; transport?: string; lc_scope?: string;
}
interface Stats {
  total: number; active: number; disabled: number; core: number; critical: number;
  warning: number; library?: number; locked?: number;
}

const MODULES = ["all", "UCP_ISBP", "INCOTERMS", "HS", "CISG", "UNIDROIT", "URC", "URDG", "MC99", "RKC", "CORE", "STANDARD"];
const scrollCls = "[scrollbar-width:thin] [scrollbar-color:#0ea5e9_#e2e8f0]";

export default function RulesPage() {
  const [tab, setTab] = useState<"engine" | "library">("engine");
  const [rules, setRules] = useState<Rule[]>([]);
  const [library, setLibrary] = useState<Rule[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [loading, setLoading] = useState(true);
  const [libLoading, setLibLoading] = useState(false);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [sev, setSev] = useState<"all" | "critical" | "warning" | "disabled">("all");
  const [mod, setMod] = useState("all");
  const [gate, setGate] = useState("all");
  const [trans, setTrans] = useState("all");
  const [lcs, setLcs] = useState("all");
  const [stat, setStat] = useState<"all" | "locked" | "optional" | "gated">("all");
  const [busy, setBusy] = useState<string | null>(null);
  const [toast, setToast] = useState<any>(null);
  const [detail, setDetail] = useState<Rule | null>(null);

  const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

  const authHeaders = useCallback(async () => {
    const supabase = createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
    const { data: { session } } = await supabase.auth.getSession();
    const h: any = {};
    if (session?.access_token) h["Authorization"] = "Bearer " + session.access_token;
    return h;
  }, []);

  const load = useCallback(async () => {
    setLoading(true); setErr("");
    try {
      const res = await fetch(backendUrl + "/api/rules", { headers: await authHeaders() });
      if (!res.ok) throw new Error("Backend /api/rules returned " + res.status);
      const d = await res.json();
      setRules(d.rules || []); setStats(d.stats || null);
    } catch (e: any) { setErr(e.message || "Rules load failed"); }
    setLoading(false);
  }, [backendUrl, authHeaders]);

  const loadLibrary = useCallback(async () => {
    if (library.length) return;
    setLibLoading(true);
    try {
      const res = await fetch(backendUrl + "/api/rules/library");
      if (res.ok) setLibrary(((await res.json()).library || []) as Rule[]);
    } catch {}
    setLibLoading(false);
  }, [backendUrl, library.length]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (tab === "library") loadLibrary(); }, [tab, loadLibrary]);
  useEffect(() => { if (toast) { const t = setTimeout(() => setToast(null), 2500); return () => clearTimeout(t); } }, [toast]);

  const resetRules = async () => {
    try {
      const res = await fetch(backendUrl + "/api/rules/reset", { method: "POST", headers: await authHeaders() });
      if (!res.ok) throw new Error("Reset failed");
      setToast({ message: "Rule preferences reset to defaults for your account", type: "success" });
      load();
    } catch (e: any) { setToast({ message: e.message, type: "error" }); }
  };

  const toggle = async (r: Rule) => {
    if (r.locked || r.core || !r.executable) return;
    setBusy(r.rule_id);
    try {
      const res = await fetch(backendUrl + "/api/rules/toggle",
        { method: "POST", headers: { "Content-Type": "application/json", ...(await authHeaders()) },
          body: JSON.stringify({ rule_id: r.rule_id, enabled: !r.enabled }) });
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        throw new Error(d.detail || "Toggle failed");
      }
      setRules(p => p.map(x => x.rule_id === r.rule_id ? { ...x, enabled: !x.enabled } : x));
      setStats(s => s ? { ...s, active: s.active + (r.enabled ? -1 : 1), disabled: s.disabled + (r.enabled ? 1 : -1) } : s);
      setToast({ message: r.title + (r.enabled ? " disabled for your account" : " enabled for your account"), type: "success" });
    } catch (e: any) { setToast({ message: e.message, type: "error" }); }
    setBusy(null);
  };

  const shown = rules.filter(r => {
    const t = (r.title + " " + r.rule_id + " " + r.desc + " " + (r.cite?.ref || "")).toLowerCase();
    if (q && !t.includes(q.toLowerCase())) return false;
    if (mod !== "all" && (r.module || "CORE") !== mod) return false;
    if (gate !== "all" && (r.gate || "") !== gate) return false;
    if (trans !== "all" && (r.transport || "any") !== trans) return false;
    if (lcs !== "all" && (r.lc_scope || "any") !== lcs) return false;
    if (stat === "locked" && !(r.locked || r.core)) return false;
    if (stat === "optional" && ((r.locked || r.core) || r.executable === false)) return false;
    if (stat === "gated" && r.executable !== false) return false;
    if (sev === "critical") return r.severity === "critical";
    if (sev === "warning") return r.severity === "warning";
    if (sev === "disabled") return !r.enabled;
    return true;
  });

  const shownLib = library.filter(r => {
    const t = (r.title + " " + r.rule_id + " " + (r.cite?.ref || "")).toLowerCase();
    if (q && !t.includes(q.toLowerCase())) return false;
    if (mod !== "all" && (r.module || "CORE") !== mod) return false;
    return true;
  });

  const Stat = ({ label, value, tone }: any) => (
    <div className="rounded-2xl border border-slate-200 p-3 sm:p-4 bg-white shadow-sm">
      <p className="text-[10px] sm:text-[11px] font-bold uppercase tracking-wider text-slate-400">{label}</p>
      <p className={"text-xl sm:text-2xl font-black mt-1 " + tone}>{value}</p>
    </div>
  );

  const CiteLine = ({ c }: { c?: Cite }) => c?.ref ? (
    <p className="text-[10px] text-slate-400 font-mono mt-1 flex items-center gap-1">
      <BookOpen className="w-3 h-3 shrink-0" /> [{c.type}] {c.ref}
    </p>
  ) : null;

  return (
    <div className="p-4 sm:p-8 max-w-6xl mx-auto space-y-5 animate-in fade-in">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-extrabold text-slate-900 flex items-center gap-3">
            <Scale className="w-7 h-7 text-sky-600" /> Compliance Rules
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Every rule cites its source book and article. Locked integrity checks always run; optional checks are your choice.
            The LC/UCP mode toggle lives on the AI Docs page.
          </p>
        </div>
        <div className="flex gap-2">
          <button onClick={resetRules}
            className="self-start px-4 py-2.5 bg-white border border-slate-200 rounded-xl hover:bg-slate-50 text-sm font-bold text-slate-600">
            Reset
          </button>
          <button onClick={load} className="self-start p-2.5 bg-white border border-slate-200 rounded-xl hover:bg-slate-50">
            <RefreshCw className={"w-4 h-4 text-slate-600 " + (loading ? "animate-spin" : "")} />
          </button>
        </div>
      </div>

      <div className="flex gap-2">
        <button onClick={() => setTab("engine")}
          className={"px-4 py-2 rounded-xl text-sm font-bold border " + (tab === "engine" ? "bg-slate-900 text-white border-slate-900" : "bg-white text-slate-600 border-slate-200")}>
          Engine Rules
        </button>
        <button onClick={() => setTab("library")}
          className={"px-4 py-2 rounded-xl text-sm font-bold border flex items-center gap-2 " + (tab === "library" ? "bg-sky-600 text-white border-sky-600" : "bg-white text-slate-600 border-slate-200")}>
          <Library className="w-4 h-4" /> Legal Library {stats?.library ? `(${stats.library})` : ""}
        </button>
      </div>

      {tab === "engine" && stats && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2 sm:gap-3">
          <Stat label="Engine Rules" value={stats.total} tone="text-slate-900" />
          <Stat label="Active Now" value={stats.active} tone="text-emerald-600" />
          <Stat label="Locked (always on)" value={stats.locked ?? stats.core} tone="text-slate-700" />
          <Stat label="Critical Severity" value={stats.critical} tone="text-rose-500" />
        </div>
      )}

      <div className="flex flex-col gap-2">
        <div className="relative">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search rule, citation, book..."
            className="w-full pl-9 pr-4 py-2.5 bg-white border border-slate-200 rounded-xl text-sm outline-none focus:border-sky-500" />
        </div>
        <div className={"flex gap-2 overflow-x-auto pb-1 " + scrollCls}>
          {MODULES.map(m => (
            <button key={m} onClick={() => setMod(m)}
              className={"px-3 py-1.5 rounded-full text-xs font-bold border whitespace-nowrap " +
                (mod === m ? "bg-slate-900 text-white border-slate-900" : "bg-white text-slate-600 border-slate-200")}>
              {m === "all" ? "All modules" : m}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          <select value={gate} onChange={e => setGate(e.target.value)}
            className="px-3 py-1.5 bg-white border border-slate-200 rounded-xl text-xs font-bold text-slate-600">
            <option value="all">All gates</option>
            <option value="G1_LC">G1 LC</option>
            <option value="G2_SEA">G2 Sea</option>
            <option value="G3_AIR">G3 Air</option>
            <option value="G4_COLLECTION">G4 Collection</option>
            <option value="G5_GUARANTEE">G5 Guarantee</option>
            <option value="G6_CUSTOMS">G6 Customs</option>
            <option value="G7_CONTRACT">G7 Contract</option>
            <option value="G8_INCOTERMS">G8 Incoterms</option>
          </select>
          <select value={trans} onChange={e => setTrans(e.target.value)}
            className="px-3 py-1.5 bg-white border border-slate-200 rounded-xl text-xs font-bold text-slate-600">
            <option value="all">Any transport</option>
            <option value="air">Air only</option>
            <option value="sea">Sea only</option>
            <option value="any">Mode-neutral</option>
          </select>
          <select value={lcs} onChange={e => setLcs(e.target.value)}
            className="px-3 py-1.5 bg-white border border-slate-200 rounded-xl text-xs font-bold text-slate-600">
            <option value="all">Any LC scope</option>
            <option value="any">LC & non-LC</option>
            <option value="lc_only">LC only</option>
            <option value="non_lc">Non-LC only</option>
            <option value="collection">Collection</option>
          </select>
          {(["all", "locked", "optional", "gated"] as const).map(s => (
            <button key={s} onClick={() => setStat(s)}
              className={"px-3 py-1.5 rounded-full text-xs font-bold capitalize border " +
                (stat === s ? "bg-slate-900 text-white border-slate-900" : "bg-white text-slate-600 border-slate-200")}>
              {s}
            </button>
          ))}
        </div>
        {tab === "engine" && (
          <div className="flex gap-2">
            {(["all", "critical", "warning", "disabled"] as const).map(f => (
              <button key={f} onClick={() => setSev(f)}
                className={"px-3 py-1.5 rounded-full text-xs font-bold capitalize border " +
                  (sev === f ? "bg-sky-600 text-white border-sky-600" : "bg-white text-slate-600 border-slate-200")}>
                {f}
              </button>
            ))}
          </div>
        )}
      </div>

      {err && <div className="p-4 bg-rose-50 border border-rose-200 rounded-xl text-sm font-bold text-rose-700">{err}</div>}

      {tab === "engine" && (
        <div className="space-y-2">
          {loading && <div className="flex items-center justify-center py-16 gap-3 text-sm font-bold text-slate-500">
            <RefreshCw className="w-5 h-5 animate-spin" /> Loading rules...</div>}
          {shown.map(r => {
            const locked = !!(r.locked || r.core);
            return (
              <div key={r.rule_id}
                className={"flex flex-col sm:flex-row sm:items-center gap-3 p-4 rounded-2xl border bg-white shadow-sm " +
                  (r.enabled ? "border-slate-200" : "border-amber-200 bg-amber-50/40")}>
                <div className="flex items-start gap-3 flex-1 min-w-0">
                  <div className={"p-2.5 rounded-xl shrink-0 " + (r.severity === "critical" ? "bg-rose-50" : "bg-amber-50")}>
                    {r.severity === "critical" ? <ShieldAlert className="w-5 h-5 text-rose-600" /> : <AlertTriangle className="w-5 h-5 text-amber-600" />}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <h3 className="text-sm font-bold text-slate-900">{r.title}</h3>
                      <span className="px-2 py-0.5 bg-sky-50 text-sky-700 border border-sky-200 text-[10px] font-bold rounded-md">{r.module || "CORE"}</span>
                      {locked ? (
                        <span className="px-2 py-0.5 bg-slate-900 text-white text-[10px] font-bold rounded-md flex items-center gap-1">
                          <Lock className="w-3 h-3" /> LOCKED - ALWAYS ON
                        </span>
                      ) : (
                        <span className="px-2 py-0.5 bg-emerald-50 text-emerald-700 border border-emerald-200 text-[10px] font-bold rounded-md">
                          {r.executable === false ? "GATED - AWAITING INPUT" : "OPTIONAL - YOUR CHOICE"}
                        </span>
                      )}
                      {r.cite?.lc_only && <span className="px-2 py-0.5 bg-indigo-50 text-indigo-600 text-[10px] font-bold rounded-md">LC-ONLY</span>}
                    </div>
                    <p className="text-xs text-slate-500 mt-0.5 line-clamp-2">{r.desc}</p>
                    <CiteLine c={r.cite} />
                  </div>
                </div>
                <div className="flex items-center gap-3 shrink-0 self-end sm:self-center">
                  <button onClick={() => setDetail(r)}
                    className="px-3 py-1.5 text-xs font-bold text-sky-700 bg-sky-50 border border-sky-200 rounded-lg hover:bg-sky-100">
                    Detail
                  </button>
                  <span className={"text-[11px] font-bold " + (r.enabled ? "text-emerald-600" : "text-amber-600")}>{r.enabled ? "ON" : "OFF"}</span>
                  {locked ? (
                    <span title="Mandatory integrity check - cannot be disabled"
                      className="relative inline-flex h-7 w-12 items-center rounded-full bg-emerald-500 cursor-not-allowed">
                      <span className="inline-block h-5 w-5 translate-x-6 rounded-full bg-white shadow flex items-center justify-center">
                        <Lock className="w-3 h-3 text-emerald-600" />
                      </span>
                    </span>
                  ) : (
                    <button onClick={() => toggle(r)} disabled={busy === r.rule_id || r.executable === false}
                      title={r.enabled ? "Disable for your account" : "Enable for your account"}
                      className={"relative inline-flex h-7 w-12 items-center rounded-full transition-colors " +
                        (r.enabled ? "bg-emerald-500" : "bg-slate-300") + (busy === r.rule_id ? " opacity-50" : "")}>
                      {busy === r.rule_id ? <Loader2 className="w-4 h-4 text-white animate-spin" /> :
                        <span className={"inline-block h-5 w-5 transform rounded-full bg-white shadow transition-transform " +
                          (r.enabled ? "translate-x-6" : "translate-x-1")} />}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
          {!loading && shown.length === 0 && <div className="p-10 text-center text-sm text-slate-400 border-2 border-dashed rounded-2xl">No rules matched your filters.</div>}
        </div>
      )}

      {tab === "library" && (
        <div className="space-y-2">
          <div className="p-4 bg-sky-50 border border-sky-200 rounded-xl text-xs text-sky-800 leading-5">
            Verified legal catalog (UCP 600, ISBP 745, Hague-Visby, Hamburg, MC99, RKC, HS, UNIDROIT, CISG, Incoterms 2020, URC 522, URDG 758).
            These entries are reference-only: they activate automatically once their document parser and applicability gate are live.
            They are not counted as engine rules and have no on/off state.
          </div>
          {libLoading && <div className="flex items-center justify-center py-16 gap-3 text-sm font-bold text-slate-500">
            <RefreshCw className="w-5 h-5 animate-spin" /> Loading library...</div>}
          {shownLib.map(r => (
            <div key={r.rule_id} className="p-4 rounded-2xl border border-slate-200 bg-white shadow-sm">
              <div className="flex items-center gap-2 flex-wrap">
                <h3 className="text-sm font-bold text-slate-900">{r.title}</h3>
                <span className="px-2 py-0.5 bg-sky-50 text-sky-700 border border-sky-200 text-[10px] font-bold rounded-md">{r.module}</span>
                <span className="px-2 py-0.5 bg-slate-100 text-slate-500 text-[10px] font-bold rounded-md">REFERENCE</span>
                {r.covered_by && <span className="px-2 py-0.5 bg-emerald-50 text-emerald-600 text-[10px] font-bold rounded-md">ALREADY COVERED BY {r.covered_by}</span>}
              </div>
              <p className="text-xs text-slate-500 mt-1">{r.desc}</p>
              <CiteLine c={r.cite} />
              <button onClick={() => setDetail(r)}
                className="mt-2 px-3 py-1.5 text-xs font-bold text-sky-700 bg-sky-50 border border-sky-200 rounded-lg hover:bg-sky-100">
                Detail
              </button>
            </div>
          ))}
          {!libLoading && shownLib.length === 0 && <div className="p-10 text-center text-sm text-slate-400 border-2 border-dashed rounded-2xl">No library entries matched.</div>}
        </div>
      )}

      {detail && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center p-0 sm:p-4 bg-slate-900/60 backdrop-blur-sm" onClick={() => setDetail(null)}>
          <div className={"bg-white w-full sm:max-w-lg sm:rounded-2xl rounded-t-2xl max-h-[85vh] overflow-y-auto p-5 space-y-4 " + scrollCls} onClick={e => e.stopPropagation()}>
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
              {detail.cite?.quote && <p className="text-xs text-slate-600 italic mt-2 leading-5">"{detail.cite.quote}"</p>}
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
            <p className="text-xs text-slate-500 leading-5">
              {detail.status === "library"
                ? "Reference entry from the verified legal catalog. It will execute automatically once its document parser and applicability gate are available."
                : detail.status === "gated"
                  ? "Registered legal rule with applicability gate. It produces no findings until its required document parser is live; it can never fake a PASS."
                  : (detail.locked || detail.core)
                    ? "Mandatory integrity check. It always runs on every scan and cannot be disabled, so weight, HS-code, seal and party conflicts can never be silently ignored."
                    : "Optional check. You can enable or disable it for your own account at any time; the choice is saved per user."}
            </p>
          </div>
        </div>
      )}

      {toast && <div className={"fixed bottom-6 right-6 px-5 py-4 rounded-xl shadow-lg border text-sm font-bold " +
        (toast.type === "success" ? "bg-emerald-50 border-emerald-200 text-emerald-800" : "bg-rose-50 border-rose-200 text-rose-800")}>{toast.message}</div>}
    </div>
  );
}