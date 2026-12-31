"use client";
import React, { useState, useEffect, useCallback } from "react";
import { Scale, Plus, Trash2, Lock, ShieldAlert, AlertTriangle, KeyRound, RefreshCw, CheckCircle2, ScrollText, Loader2, Search } from "lucide-react";
const DOCS = ["invoice", "packing_list", "bill_of_lading"];
const FIELDS = ["invoice_number","invoice_date","seller_name","buyer_name","total_amount","currency","incoterms","hs_code","country_of_origin","net_weight","gross_weight","number_of_packages","cbm","container_number","seal_number","vessel_name","voyage_number","port_of_loading","port_of_discharge","freight_terms","mark_and_numbers","goods_description","notify_party","quantity","bl_number","bl_date"];
export default function MasterRulesPage() {
  const [key, setKey] = useState("");
  const [pw, setPw] = useState("");
  const [rules, setRules] = useState<any[]>([]);
  const [custom, setCustom] = useState<any[]>([]);
  const [users, setUsers] = useState<any[]>([]);
  const [selectedUser, setSelectedUser] = useState("");
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [q, setQ] = useState("");
  const [toast, setToast] = useState<any>(null);
  const [form, setForm] = useState({ title: "", descr: "", doc_a: "invoice", field_a: "total_amount", doc_b: "packing_list", field_b: "total_amount", match_type: "numeric", tolerance: 1, severity: "WARNING" });
  const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
  const H = (extra: any = {}) => ({
    "Content-Type": "application/json",
    ...(key && key !== "authenticated" ? { Authorization: `Bearer ${key}` } : {}),
    ...extra,
  });
  const load = useCallback(async () => {
    if (!key) return;
    setLoading(true); setErr("");
    try {
      const [userResponse, customResponse] = await Promise.all([
        fetch(backendUrl + "/api/master-admin/users", { headers: H() }),
        fetch(backendUrl + "/api/rules/custom", { headers: H() }),
      ]);
      if (customResponse.status === 401 || userResponse.status === 401) {
        setKey("");
        return;
      }
      if (!userResponse.ok || !customResponse.ok) throw new Error("Admin rule data could not be loaded.");
      const availableUsers = (await userResponse.json()).users || [];
      setUsers(availableUsers);
      setCustom((await customResponse.json()).rules || []);
      const targetUser = selectedUser || availableUsers[0]?.id || "";
      if (!selectedUser && targetUser) setSelectedUser(targetUser);
      if (targetUser) {
        const rulesResponse = await fetch(`${backendUrl}/api/rules/master/${encodeURIComponent(targetUser)}`, { headers: H() });
        if (!rulesResponse.ok) throw new Error("Built-in rules could not be loaded.");
        setRules((await rulesResponse.json()).rules || []);
      } else {
        setRules([]);
      }
    } catch (e: any) { setErr("Backend se rules load nahi ho sake - backend restart kar ke retry karein."); }
    finally { setLoading(false); }
  }, [key, selectedUser]);
  useEffect(() => {
    const token = sessionStorage.getItem("falctrust_admin_token") || "";
    const expiresAt = Number(sessionStorage.getItem("falctrust_admin_expires_at") || 0);
    if (!token || expiresAt <= Date.now()) {
      sessionStorage.removeItem("falctrust_admin_token");
      sessionStorage.removeItem("falctrust_admin_expires_at");
      return;
    }
    fetch(backendUrl + "/api/admin/session", { headers: { Authorization: `Bearer ${token}` } })
      .then(response => setKey(response.ok ? token : ""))
      .catch(() => setKey(""));
  }, [backendUrl]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!key || key === "authenticated") return;
    const expiresAt = Number(sessionStorage.getItem("falctrust_admin_expires_at") || 0);
    const timer = window.setTimeout(() => {
      sessionStorage.removeItem("falctrust_admin_token");
      sessionStorage.removeItem("falctrust_admin_expires_at");
      setKey("");
      setErr("Admin session expired. Sign in again.");
    }, Math.max(0, expiresAt - Date.now()));
    return () => window.clearTimeout(timer);
  }, [key]);
  useEffect(() => { if (toast) { const t = setTimeout(() => setToast(null), 2600); return () => clearTimeout(t); } }, [toast]);
  const submit = async () => {
    setBusy(true);
    try {
      const res = await fetch(backendUrl + "/api/rules/custom", { method: "POST", headers: H(), body: JSON.stringify(form), credentials: "include" });
      if (!res.ok) { const d = await res.json().catch(() => ({})); throw new Error(d.detail || "Save failed"); }
      setToast({ type: "success", message: "Rule saved - engine applies it immediately." });
      setOpen(false); setForm({ ...form, title: "", descr: "" }); load();
    } catch (e: any) { setToast({ type: "error", message: e.message }); }
    setBusy(false);
  };
  const loginAdmin = async () => {
    setBusy(true);
    setErr("");
    try {
      const response = await fetch(backendUrl + "/api/admin/login", {
        method: "POST", headers: { "Content-Type": "application/json" },
        credentials: "include", body: JSON.stringify({ password: pw }),
      });
      if (!response.ok) throw new Error("Invalid password or admin service unavailable.");
      const session = await response.json();
      if (!session.access_token || session.expires_in !== 1800) throw new Error("Admin session response is invalid.");
      setPw("");
      sessionStorage.setItem("falctrust_admin_token", session.access_token);
      sessionStorage.setItem("falctrust_admin_expires_at", String(Date.now() + session.expires_in * 1000));
      setKey(session.access_token);
    } catch (error) {
      setErr(error instanceof Error ? error.message : "Admin sign-in failed.");
    } finally {
      setBusy(false);
    }
  };
  const tog = async (c: any) => { await fetch(backendUrl + "/api/rules/custom/toggle", { method: "POST", headers: H(), body: JSON.stringify({ id: c.id, enabled: !c.enabled }), credentials: "include" }); load(); };
  const del = async (c: any) => { await fetch(backendUrl + "/api/rules/custom/" + c.id, { method: "DELETE", headers: H(), credentials: "include" }); load(); };
  const toggleBuiltIn = async (rule: any) => {
    try {
      const response = await fetch(backendUrl + "/api/rules/master/toggle", {
        method: "POST", headers: H(), credentials: "include",
        body: JSON.stringify({ user_id: selectedUser, rule_id: rule.rule_id, enabled: !rule.enabled }),
      });
      if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        throw new Error(result.detail || "Rule update failed.");
      }
      await load();
    } catch (error) {
      setErr(error instanceof Error ? error.message : "Rule update failed.");
    }
  };
  const inp = "w-full px-3 py-2.5 bg-white border border-slate-200 rounded-xl text-sm text-slate-800 outline-none focus:border-sky-500 focus:ring-2 focus:ring-sky-100 transition-all";
  const lbl = "block text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-1.5";
  const built = rules.filter(r => !r.custom).filter(r => !q || (r.title + " " + r.rule_id).toLowerCase().includes(q.toLowerCase()));
  const coreCount = rules.filter(r => r.core).length;
  if (!key) return (
    <div className="min-h-screen bg-slate-100 flex items-center justify-center p-6">
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-8 w-full max-w-sm space-y-4">
        <h1 className="text-xl font-extrabold text-slate-900 flex items-center gap-2"><KeyRound className="w-5 h-5 text-sky-600" /> Master Rules Access</h1>
        <input type="password" value={pw} onChange={e => setPw(e.target.value)} onKeyDown={e => e.key === "Enter" && pw && loginAdmin()} placeholder="Master password" className={inp} />
        {err && <p role="alert" className="text-sm font-semibold text-rose-700">{err}</p>}
        <button onClick={loginAdmin} disabled={!pw || busy} className="w-full py-3 rounded-xl bg-slate-900 hover:bg-slate-800 text-white font-bold text-sm disabled:bg-slate-300">Unlock</button>
      </div>
    </div>
  );
  return (
    <div className="p-4 sm:p-8 max-w-6xl mx-auto space-y-6 animate-in fade-in">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-extrabold text-slate-900 flex items-center gap-3"><ScrollText className="w-7 h-7 text-sky-600" /> Rules Control (Master)</h1>
          <p className="text-sm text-slate-500 mt-1">Built-in rules appear automatically from code. Add a new rule with a simple title - it applies instantly.</p>
        </div>
        <div className="flex gap-3">
          <select aria-label="Rule settings customer" value={selectedUser} onChange={e => setSelectedUser(e.target.value)} className="max-w-[240px] rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800">
            {!users.length && <option value="">No customer accounts</option>}
            {users.map((account: any) => <option key={account.id} value={account.id}>{account.full_name || account.email} · {account.email}</option>)}
          </select>
          <button onClick={load} className="p-2.5 bg-white border border-slate-200 rounded-xl hover:bg-slate-50"><RefreshCw className={"w-4 h-4 text-slate-600 " + (loading ? "animate-spin" : "")} /></button>
          <button onClick={() => setOpen(!open)} className="px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-bold flex items-center gap-2"><Plus className="w-4 h-4" /> Add Rule</button>
        </div>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {[["Total Rules", rules.length, "text-slate-900"], ["Core Locked", coreCount, "text-slate-700"], ["Custom", custom.length, "text-sky-600"], ["Custom Active", custom.filter(c => c.enabled).length, "text-emerald-600"]].map(([l, v, c]: any) => (
          <div key={l} className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400">{l}</p>
            <p className={"text-2xl font-black mt-1 " + c}>{loading ? "-" : v}</p>
          </div>
        ))}
      </div>
      {err && <div className="p-4 bg-rose-50 border border-rose-200 rounded-xl text-sm font-bold text-rose-700 flex items-center gap-2"><AlertTriangle className="w-4 h-4" /> {err}</div>}
      {open && (
        <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="md:col-span-2"><label className={lbl}>Rule Title</label><input value={form.title} onChange={e => setForm({ ...form, title: e.target.value })} placeholder="e.g. Invoice total must match Packing List total" className={inp} /></div>
          <div><label className={lbl}>Severity</label><select value={form.severity} onChange={e => setForm({ ...form, severity: e.target.value })} className={inp}><option value="WARNING">WARNING</option><option value="CRITICAL_FAIL">CRITICAL FAIL</option></select></div>
          <div className="md:col-span-3"><label className={lbl}>Description (optional)</label><input value={form.descr} onChange={e => setForm({ ...form, descr: e.target.value })} className={inp} /></div>
          <div><label className={lbl}>Doc A</label><select value={form.doc_a} onChange={e => setForm({ ...form, doc_a: e.target.value })} className={inp}>{DOCS.map(d => <option key={d}>{d}</option>)}</select></div>
          <div><label className={lbl}>Field A</label><select value={form.field_a} onChange={e => setForm({ ...form, field_a: e.target.value })} className={inp}>{FIELDS.map(f => <option key={f}>{f}</option>)}</select></div>
          <div><label className={lbl}>Match Type</label><select value={form.match_type} onChange={e => setForm({ ...form, match_type: e.target.value })} className={inp}><option value="exact">Exact (100%)</option><option value="fuzzy">Fuzzy (spelling tolerant)</option><option value="numeric">Numeric (tolerance %)</option><option value="presence">Presence (must exist)</option></select></div>
          <div><label className={lbl}>Doc B</label><select value={form.doc_b} onChange={e => setForm({ ...form, doc_b: e.target.value })} className={inp}>{DOCS.map(d => <option key={d}>{d}</option>)}</select></div>
          <div><label className={lbl}>Field B</label><select value={form.field_b} onChange={e => setForm({ ...form, field_b: e.target.value })} className={inp}>{FIELDS.map(f => <option key={f}>{f}</option>)}</select></div>
          <div><label className={lbl}>Tolerance (%)</label><input type="number" step="0.1" value={form.tolerance} onChange={e => setForm({ ...form, tolerance: parseFloat(e.target.value) || 0 })} className={inp} /></div>
          <div className="md:col-span-3 flex justify-end gap-3">
            <button onClick={() => setOpen(false)} className="px-5 py-2.5 rounded-xl border border-slate-200 text-slate-600 text-sm font-bold">Cancel</button>
            <button onClick={submit} disabled={busy || !form.title} className="px-6 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-bold disabled:bg-slate-300 flex items-center gap-2">{busy ? <><Loader2 className="w-4 h-4 animate-spin" /> Saving...</> : <><Plus className="w-4 h-4" /> Save Rule</>}</button>
          </div>
        </div>
      )}
      <section>
        <h2 className="text-sm font-bold uppercase tracking-wider text-slate-600 mb-3">Custom Rules (yours)</h2>
        <div className="space-y-2">
          {loading && <div className="flex items-center justify-center py-12 gap-3 text-sm font-bold text-slate-500"><Loader2 className="w-5 h-5 animate-spin" /> Loading...</div>}
          {!loading && custom.length === 0 && <div className="p-10 text-center text-sm text-slate-400 border-2 border-dashed border-slate-200 rounded-2xl bg-white">No custom rules yet - use Add Rule to create one.</div>}
          {custom.map(c => (
            <div key={c.id} className={"flex items-center gap-4 p-4 rounded-2xl border bg-white shadow-sm " + (c.enabled ? "border-slate-200" : "border-rose-200 bg-rose-50/40")}>
              <div className={"p-2.5 rounded-xl shrink-0 " + (c.severity === "CRITICAL_FAIL" ? "bg-rose-50" : "bg-amber-50")}>
                {c.severity === "CRITICAL_FAIL" ? <ShieldAlert className="w-5 h-5 text-rose-600" /> : <AlertTriangle className="w-5 h-5 text-amber-600" />}
              </div>
              <div className="flex-1 min-w-0">
                <h3 className="text-sm font-bold text-slate-900">{c.title}</h3>
                <p className="text-xs text-slate-500 mt-0.5">{c.doc_a}.{c.field_a} {c.match_type} vs {c.doc_b}.{c.field_b} (tol {c.tolerance}%)</p>
                {c.descr && <p className="text-xs text-slate-400 mt-0.5">{c.descr}</p>}
              </div>
              <button onClick={() => tog(c)} className={"relative inline-flex h-7 w-12 items-center rounded-full " + (c.enabled ? "bg-emerald-500" : "bg-rose-400")}>
                <span className={"inline-block h-5 w-5 transform rounded-full bg-white shadow transition-transform " + (c.enabled ? "translate-x-6" : "translate-x-1")} />
              </button>
              <button onClick={() => del(c)} className="p-2 rounded-xl hover:bg-rose-50"><Trash2 className="w-4 h-4 text-rose-500" /></button>
            </div>
          ))}
        </div>
      </section>
      <section>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-sm font-bold uppercase tracking-wider text-slate-600">Built-in Rules (auto-registered)</h2>
          <div className="relative w-56"><Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" /><input value={q} onChange={e => setQ(e.target.value)} placeholder="Search rules..." className={inp + " pl-9 py-2"} /></div>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
          {loading && [1,2,3,4,5,6].map(i => <div key={i} className="h-28 bg-slate-200 rounded-2xl animate-pulse" />)}
          {!loading && built.map(r => (
            <div key={r.rule_id} className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm">
              <div className="flex items-start justify-between gap-2">
                <h3 className="text-sm font-bold text-slate-900">{r.title}</h3>
                {r.core || r.locked ? <span className="px-2 py-0.5 bg-slate-900 text-white text-[10px] font-bold rounded-md flex items-center gap-1 shrink-0"><Lock className="w-3 h-3" /> {r.enabled ? "LOCKED ON" : "LOCKED"}</span>
                  : <button type="button" role="switch" aria-checked={r.enabled} aria-label={`${r.enabled ? "Disable" : "Enable"} ${r.title}`} onClick={() => toggleBuiltIn(r)} className={"relative inline-flex h-6 w-11 items-center rounded-full shrink-0 " + (r.enabled ? "bg-emerald-500" : "bg-rose-400")}>
                    <span className={"inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform " + (r.enabled ? "translate-x-6" : "translate-x-1")} />
                  </button>}
              </div>
              <p className="text-[11px] text-slate-500 mt-1">{r.desc}</p>
              <div className="flex items-center gap-2 mt-2">
                <span className={"px-2 py-0.5 text-[10px] font-bold rounded-md " + (r.severity === "critical" ? "bg-rose-50 text-rose-600" : "bg-amber-50 text-amber-700")}>{r.severity === "critical" ? "CRITICAL FAIL" : "WARNING"}</span>
                <span className="text-[10px] font-mono text-slate-400">{r.docs}</span>
              </div>
            </div>
          ))}
        </div>
      </section>
      {toast && <div className={"fixed bottom-6 right-6 px-5 py-4 rounded-xl shadow-lg border text-sm font-bold flex items-center gap-2 " + (toast.type === "success" ? "bg-emerald-50 border-emerald-200 text-emerald-800" : "bg-rose-50 border-rose-200 text-rose-800")}>{toast.type === "success" ? <CheckCircle2 className="w-4 h-4" /> : <AlertTriangle className="w-4 h-4" />} {toast.message}</div>}
    </div>
  );
}
