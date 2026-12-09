"use client";
import React, { useState, useEffect, useCallback } from "react";
import { ShieldCheck, Activity, Database, Users as UsersIcon, MessageCircle, CreditCard, LogOut, RefreshCw, Search, Lock, Unlock, Check, X, Send, Loader2, Scale, Eye, KeyRound } from "lucide-react";
export default function MasterAdmin() {
  const [mounted, setMounted] = useState(false);
  const [key, setKey] = useState("");
  const [pw, setPw] = useState("");
  const [tab, setTab] = useState("overview");
  const [ov, setOv] = useState<any>(null);
  const [filter, setFilter] = useState<"total" | "active" | "blocked">("total");
  const [trades, setTrades] = useState<any[]>([]);
  const [threads, setThreads] = useState<any[]>([]);
  const [openThread, setOpenThread] = useState<any>(null);
  const [msgs, setMsgs] = useState<any[]>([]);
  const [reply, setReply] = useState("");
  const [payments, setPayments] = useState<any[]>([]);
  const [payFilter, setPayFilter] = useState("pending");
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState("");
  const [toast, setToast] = useState<any>(null);
  const [shot, setShot] = useState<string | null>(null);
  const [detail, setDetail] = useState<any>(null);
  const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
  const H = { "Content-Type": "application/json", "x-admin-key": key } as any;
  useEffect(() => { setKey(sessionStorage.getItem("orbit_master_key") || ""); setMounted(true); }, []);
  const load = useCallback(async () => {
    if (!key) return;
    try {
      if (tab === "overview" || tab === "users") { const r = await fetch(API + "/api/master-admin/overview", { headers: H }); if (r.ok) setOv(await r.json()); else if (r.status === 403) { sessionStorage.removeItem("orbit_master_key"); setKey(""); setToast({ t: "err", m: "Wrong master password - try again." }); } }
      if (tab === "trades") { const r = await fetch(API + "/api/master-admin/trades", { headers: H }); if (r.ok) setTrades((await r.json()).trades || []); }
      if (tab === "support") { const r = await fetch(API + "/api/master-admin/support/threads", { headers: H }); if (r.ok) setThreads((await r.json()).threads || []); }
      if (tab === "upgrade") { const r = await fetch(API + "/api/master-admin/payments", { headers: H }); if (r.ok) setPayments((await r.json()).payments || []); }
    } catch {}
  }, [key, tab]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (toast) { const t = setTimeout(() => setToast(null), 2600); return () => clearTimeout(t); } }, [toast]);
  const openTh = async (t: any) => { setOpenThread(t); const r = await fetch(API + "/api/master-admin/support/threads/" + t.id + "/messages", { headers: H }); if (r.ok) setMsgs((await r.json()).messages || []); };
  const sendReply = async () => { if (!reply.trim() || !openThread) return; setBusy("reply"); await fetch(API + "/api/master-admin/support/threads/" + openThread.id + "/reply", { method: "POST", headers: H, body: JSON.stringify({ body: reply }) }); setReply(""); await openTh(openThread); setBusy(""); load(); };
  const act = async (url: string, body: any, msg: string) => { setBusy(url); const r = await fetch(API + url, { method: "POST", headers: H, body: JSON.stringify(body) }); setBusy(""); if (r.ok) { setToast({ t: "ok", m: msg }); load(); if (openThread) openTh(openThread); } else setToast({ t: "err", m: "Action failed" }); };
  const users = (ov?.users || []).filter((u: any) => filter === "total" ? true : filter === "active" ? !u.is_blocked : u.is_blocked)
    .filter((u: any) => !q || (u.email || "").toLowerCase().includes(q.toLowerCase()) || (u.full_name || "").toLowerCase().includes(q.toLowerCase()));
  const shownPay = payments.filter(p => payFilter === "all" ? true : p.status === payFilter);
  const shownTrades = trades.filter(t => !q || (t.user_email || "").includes(q) || (t.hs_code || "").includes(q) || (t.status || "").includes(q.toUpperCase()));
  const card = "rounded-2xl border border-[#123326] bg-[#0b1210] p-5";
  const inp = "w-full px-3 py-2.5 bg-[#04070a] border border-[#123326] rounded-xl text-sm text-slate-100 outline-none focus:border-emerald-500";
  if (!mounted) return <div className="fixed inset-0 z-[60] bg-[#04070a]" />;
  if (!key) return (
    <div className="fixed inset-0 z-[60] bg-[#04070a] flex items-center justify-center p-6 overflow-y-auto">
      <div className="bg-[#0b1210] border border-[#123326] rounded-2xl p-8 w-full max-w-sm space-y-4">
        <h1 className="text-xl font-extrabold text-white flex items-center gap-2"><ShieldCheck className="w-5 h-5 text-emerald-400" /> MASTER ADMIN</h1>
        <input type="password" value={pw} onChange={e => setPw(e.target.value)} onKeyDown={e => e.key === "Enter" && (sessionStorage.setItem("orbit_master_key", pw), setKey(pw))} placeholder="Master password" className={inp} />
        <button onClick={() => { sessionStorage.setItem("orbit_master_key", pw); setKey(pw); }} disabled={!pw} className="w-full py-3 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-sm disabled:bg-slate-700 flex items-center justify-center gap-2"><KeyRound className="w-4 h-4" /> Unlock</button>
      </div>
    </div>
  );
  const Nav = ({ id, icon: Icon, label }: any) => (
    <button onClick={() => { setTab(id); setOpenThread(null); setQ(""); }} className={"w-full flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-bold transition-colors " + (tab === id ? "bg-emerald-950/60 text-emerald-400 border border-emerald-900" : "text-slate-400 hover:text-slate-200 border border-transparent")}>
      <Icon className="w-4 h-4" /> {label}
    </button>
  );
  return (
    <div className="fixed inset-0 z-[60] bg-[#04070a] text-slate-200 flex overflow-hidden">
      <aside className="w-60 shrink-0 border-r border-[#123326] p-4 flex flex-col gap-2">
        <div className="flex items-center gap-2 px-2 py-3 text-emerald-400 font-extrabold"><ShieldCheck className="w-5 h-5" /> MASTER ADMIN</div>
        <Nav id="overview" icon={Activity} label="Overview" />
        <Nav id="trades" icon={Database} label="Trades" />
        <Nav id="users" icon={UsersIcon} label="Users" />
        <Nav id="support" icon={MessageCircle} label="Support" />
        <Nav id="upgrade" icon={CreditCard} label="Upgrade" />
        <a href="/admin/master/rules" className="w-full flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-bold text-slate-400 hover:text-slate-200"><Scale className="w-4 h-4" /> Rules</a>
        <div className="mt-auto"><button onClick={() => { sessionStorage.removeItem("orbit_master_key"); setKey(""); }} className="w-full flex items-center justify-center gap-2 px-4 py-3 rounded-xl bg-rose-950/60 text-rose-400 font-bold text-sm border border-rose-900"><LogOut className="w-4 h-4" /> LOGOUT</button></div>
      </aside>
      <main className="flex-1 p-6 space-y-6 overflow-y-auto">
        <div className="flex items-center justify-between">
          <h1 className="text-xl font-extrabold text-white capitalize">{tab}</h1>
          <button onClick={load} className="p-2.5 rounded-xl border border-[#123326] bg-[#0b1210]"><RefreshCw className="w-4 h-4 text-slate-300" /></button>
        </div>
        {tab === "overview" && ov && (<>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            {[["total", "Total", ov.stats.total, "text-white"], ["active", "Active", ov.stats.active, "text-emerald-400"], ["blocked", "Blocked", ov.stats.blocked, "text-rose-400"]].map(([k, l, v, c]: any) => (
              <button key={k} onClick={() => setFilter(k)} className={card + " text-left transition-all " + (filter === k ? "ring-2 ring-emerald-500" : "hover:border-emerald-800")}>
                <p className="text-xs text-slate-400">{l}</p><p className={"text-3xl font-black mt-1 " + c}>{v}</p>
              </button>
            ))}
            <button onClick={() => setTab("upgrade")} className={card + " text-left hover:border-emerald-800"}>
              <p className="text-xs text-slate-400">Pending Upgrades</p><p className="text-3xl font-black mt-1 text-sky-400">{ov.stats.pending}</p>
            </button>
          </div>
          <div className={card}>
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-sm font-bold text-white capitalize">{filter} users</h3>
              <div className="relative w-64"><Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" /><input value={q} onChange={e => setQ(e.target.value)} placeholder="Search email / name" className={inp + " pl-9"} /></div>
            </div>
            <div className="overflow-x-auto"><table className="w-full text-sm">
              <thead className="text-slate-500 text-xs uppercase"><tr><th className="text-left py-2 pr-4">User</th><th className="text-left py-2 pr-4">Plan</th><th className="text-left py-2 pr-4">Scans</th><th className="text-left py-2 pr-4">Status</th><th className="text-right py-2">Action</th></tr></thead>
              <tbody>{users.map((u: any) => (
                <tr key={u.id} className="border-t border-[#123326]">
                  <td className="py-3 pr-4"><p className="font-bold text-slate-100">{u.full_name || u.email}</p><p className="text-xs text-slate-500">{u.email}</p></td>
                  <td className="py-3 pr-4 capitalize">{u.plan || "free"}</td>
                  <td className="py-3 pr-4 font-mono">{u.scans_used ?? 0}/{u.scans_limit ?? 50}</td>
                  <td className="py-3 pr-4">{u.is_blocked ? <span className="px-2 py-1 rounded-md bg-rose-950 text-rose-400 text-xs font-bold">BLOCKED</span> : <span className="px-2 py-1 rounded-md bg-emerald-950 text-emerald-400 text-xs font-bold">ACTIVE</span>}</td>
                  <td className="py-3 text-right"><button onClick={() => act("/api/master-admin/users/" + u.id + "/block", { blocked: !u.is_blocked, reason: "admin" }, u.is_blocked ? "Unblocked" : "Blocked")} className={"px-3 py-1.5 rounded-lg text-xs font-bold " + (u.is_blocked ? "bg-emerald-600 text-white" : "bg-rose-950 text-rose-400 border border-rose-900")}>{u.is_blocked ? <Unlock className="w-3 h-3 inline" /> : <Lock className="w-3 h-3 inline" />}</button></td>
                </tr>))}
                {users.length === 0 && <tr><td colSpan={5} className="py-10 text-center text-slate-500">No users in this view.</td></tr>}
              </tbody>
            </table></div>
          </div>
        </>)}
        {tab === "trades" && (
          <div className={card}>
            <div className="relative w-72 mb-4"><Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" /><input value={q} onChange={e => setQ(e.target.value)} placeholder="Search email / HS / status" className={inp + " pl-9"} /></div>
            <div className="overflow-x-auto"><table className="w-full text-sm">
              <thead className="text-slate-500 text-xs uppercase"><tr><th className="text-left py-2 pr-4">Date</th><th className="text-left py-2 pr-4">User</th><th className="text-left py-2 pr-4">Route</th><th className="text-left py-2 pr-4">Status</th><th className="text-left py-2 pr-4">Tier</th><th className="text-left py-2 pr-4">Risk</th><th className="text-right py-2">View</th></tr></thead>
              <tbody>{shownTrades.map(t => (
                <tr key={t.id} className="border-t border-[#123326]">
                  <td className="py-3 pr-4 text-slate-400">{String(t.created_at || t.date || "").slice(0, 10)}</td>
                  <td className="py-3 pr-4">{t.user_email}</td>
                  <td className="py-3 pr-4 text-xs">{t.pol || "?"} â†’ {t.pod || "?"}</td>
                  <td className="py-3 pr-4"><span className={"px-2 py-1 rounded-md text-xs font-bold " + (t.status === "PASSED" ? "bg-emerald-950 text-emerald-400" : t.status === "FAILED" ? "bg-rose-950 text-rose-400" : "bg-amber-950 text-amber-400")}>{t.status}</span></td>
                  <td className="py-3 pr-4 text-xs">{t.value_tier || "-"}</td>
                  <td className="py-3 pr-4 font-mono">{t.risk_score}</td>
                  <td className="py-3 text-right"><button onClick={() => setDetail(t)} className="p-2 rounded-lg bg-[#04070a] border border-[#123326]"><Eye className="w-4 h-4 text-sky-400" /></button></td>
                </tr>))}
                {shownTrades.length === 0 && <tr><td colSpan={7} className="py-10 text-center text-slate-500">No trades yet.</td></tr>}
              </tbody>
            </table></div>
          </div>
        )}
        {tab === "users" && ov && (
          <div className={card}>
            <div className="relative w-72 mb-4"><Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" /><input value={q} onChange={e => setQ(e.target.value)} placeholder="Search users" className={inp + " pl-9"} /></div>
            <div className="space-y-2">{(ov.users || []).filter((u: any) => !q || (u.email || "").includes(q)).map((u: any) => (
              <div key={u.id} className="flex flex-wrap items-center gap-3 p-4 rounded-xl border border-[#123326] bg-[#04070a]">
                <div className="flex-1 min-w-[200px]"><p className="font-bold text-slate-100">{u.full_name || u.email}</p><p className="text-xs text-slate-500">{u.email} Â· joined {String(u.created_at || "").slice(0, 10)}</p></div>
                <select value={u.plan || "free"} onChange={e => act("/api/master-admin/users/" + u.id + "/plan", { plan: e.target.value }, "Plan updated")} className={inp + " w-36"}>
                  {["free", "basic", "pro", "business", "annual_pro"].map(p => <option key={p} value={p}>{p}</option>)}
                </select>
                <span className="font-mono text-xs text-slate-400">{u.scans_used ?? 0}/{u.scans_limit ?? 50}</span>
                <button onClick={() => act("/api/master-admin/users/" + u.id + "/plan", { plan: u.plan || "free", reset_used: true }, "Scans reset")} className="px-3 py-1.5 rounded-lg text-xs font-bold bg-[#0b1210] border border-[#123326] text-slate-300">Reset</button>
                <button onClick={() => act("/api/master-admin/users/" + u.id + "/block", { blocked: !u.is_blocked, reason: "admin" }, u.is_blocked ? "Unblocked" : "Blocked")} className={"px-3 py-1.5 rounded-lg text-xs font-bold " + (u.is_blocked ? "bg-emerald-600 text-white" : "bg-rose-950 text-rose-400 border border-rose-900")}>{u.is_blocked ? "Unblock" : "Block"}</button>
              </div>))}
              {(ov.users || []).length === 0 && <p className="py-10 text-center text-slate-500">No users found.</p>}
            </div>
          </div>
        )}
        {tab === "support" && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <div className={card + " lg:col-span-1 space-y-2 max-h-[70vh] overflow-y-auto"}>
              {threads.map(t => (
                <button key={t.id} onClick={() => openTh(t)} className={"w-full text-left p-3 rounded-xl border transition-colors " + (openThread?.id === t.id ? "border-emerald-700 bg-emerald-950/40" : "border-[#123326] bg-[#04070a] hover:border-emerald-900")}>
                  <div className="flex items-center justify-between"><p className="font-bold text-slate-100 text-sm truncate">{t.user_name}</p>{t.unread_admin > 0 && <span className="px-2 py-0.5 rounded-full bg-emerald-600 text-white text-[10px] font-bold">{t.unread_admin}</span>}</div>
                  <p className="text-xs text-slate-500 truncate mt-1">{t.last?.body || t.subject}</p>
                  <p className="text-[10px] text-slate-600 mt-1">{String(t.last_message_at || "").slice(0, 16).replace("T", " ")}</p>
                </button>))}
              {threads.length === 0 && <p className="py-10 text-center text-slate-500 text-sm">No conversations yet.</p>}
            </div>
            <div className={card + " lg:col-span-2 flex flex-col max-h-[70vh]"}>
              {!openThread ? <p className="m-auto text-slate-500 text-sm">Select a conversation to open and reply.</p> : (<>
                <div className="pb-3 border-b border-[#123326] mb-3"><p className="font-bold text-white">{openThread.user_name}</p><p className="text-xs text-slate-500">{openThread.subject}</p></div>
                <div className="flex-1 overflow-y-auto space-y-2 pr-1">
                  {msgs.map(m => (
                    <div key={m.id} className={"max-w-[80%] p-3 rounded-2xl text-sm " + (m.sender === "admin" ? "ml-auto bg-emerald-700 text-white" : "bg-[#04070a] border border-[#123326] text-slate-200")}>
                      {m.body}<p className="text-[10px] opacity-60 mt-1">{String(m.created_at || "").slice(11, 16)}</p>
                    </div>))}
                </div>
                <div className="flex gap-2 pt-3">
                  <input value={reply} onChange={e => setReply(e.target.value)} onKeyDown={e => e.key === "Enter" && sendReply()} placeholder="Reply..." className={inp} />
                  <button onClick={sendReply} disabled={busy === "reply" || !reply.trim()} className="px-4 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white disabled:bg-slate-700">{busy === "reply" ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}</button>
                </div>
              </>)}
            </div>
          </div>
        )}
        {tab === "upgrade" && (
          <div className="space-y-4">
            <div className="flex gap-2">{["pending", "approved", "rejected", "all"].map(f => (
              <button key={f} onClick={() => setPayFilter(f)} className={"px-4 py-2 rounded-xl text-xs font-bold capitalize border " + (payFilter === f ? "bg-emerald-600 text-white border-emerald-600" : "border-[#123326] text-slate-400")}>{f}</button>))}
            </div>
            {shownPay.map(p => (
              <div key={p.id} className={card + " flex flex-wrap items-center gap-4"}>
                <div className="flex-1 min-w-[220px]">
                  <p className="font-bold text-slate-100">{p.user_email} Â· <span className="text-emerald-400">{p.plan_name}</span> Â· ${p.amount_usd}</p>
                  <p className="text-xs text-slate-500 mt-1">{p.method} Â· TID <span className="font-mono text-slate-300">{p.transaction_id}</span> Â· {String(p.created_at || "").slice(0, 16).replace("T", " ")}</p>
                  {p.admin_note && <p className="text-xs text-rose-400 mt-1">{p.admin_note}</p>}
                </div>
                {p.screenshot && <button onClick={() => setShot(p.screenshot)} className="px-3 py-1.5 rounded-lg text-xs font-bold bg-[#04070a] border border-[#123326] text-sky-400">Screenshot</button>}
                <span className={"px-2 py-1 rounded-md text-xs font-bold " + (p.status === "approved" ? "bg-emerald-950 text-emerald-400" : p.status === "rejected" ? "bg-rose-950 text-rose-400" : "bg-amber-950 text-amber-400")}>{p.status}</span>
                {p.status === "pending" && (<>
                  <button onClick={() => act("/api/master-admin/payments/" + p.id + "/approve", {}, "Package activated")} className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold flex items-center gap-1"><Check className="w-3 h-3" /> Activate</button>
                  <button onClick={() => act("/api/master-admin/payments/" + p.id + "/reject", { note: "Payment not verified" }, "Rejected")} className="px-4 py-2 rounded-xl bg-rose-950 text-rose-400 border border-rose-900 text-xs font-bold flex items-center gap-1"><X className="w-3 h-3" /> Reject</button>
                </>)}
              </div>))}
            {shownPay.length === 0 && <div className={card + " py-10 text-center text-slate-500"}>No {payFilter} requests.</div>}
          </div>
        )}
      </main>
      {shot && <div className="fixed inset-0 z-[70] bg-black/80 flex items-center justify-center p-6" onClick={() => setShot(null)}><img src={shot} alt="proof" className="max-h-[85vh] rounded-2xl border border-[#123326]" /></div>}
      {detail && <div className="fixed inset-0 z-[70] bg-black/80 flex items-center justify-center p-6" onClick={() => setDetail(null)}>
        <div className="bg-[#0b1210] border border-[#123326] rounded-2xl p-6 max-w-lg w-full max-h-[80vh] overflow-y-auto" onClick={e => e.stopPropagation()}>
          <h3 className="font-bold text-white mb-3">Analysis {String(detail.analysis_id || "").slice(0, 8)}</h3>
          <div className="space-y-1 text-xs text-slate-300">
            {["status", "risk_score", "value_tier", "currency", "incoterms", "payment_term", "pol", "pod", "shipping_line", "hs_code", "discrepancy_field", "verification_hash"].map(k => (
              <p key={k}><span className="text-slate-500">{k}:</span> <span className="font-mono break-all">{String(detail[k] ?? "-")}</span></p>))}
            <p className="text-slate-500 mt-2">doc_types: {JSON.stringify(detail.doc_types_checked || [])}</p>
            <div className="mt-3 space-y-1">{(detail.masked_9_columns?.errors_detail || []).map((e: any, i: number) => (
              <p key={i} className={e.type === "CRITICAL_FAIL" ? "text-rose-400" : "text-amber-400"}>{e.type}: {e.field} â€” {e.message}</p>))}
            </div>
          </div>
        </div>
      </div>}
      {toast && <div className={"fixed bottom-6 right-6 z-[70] px-5 py-4 rounded-xl border text-sm font-bold " + (toast.t === "ok" ? "bg-emerald-950 border-emerald-800 text-emerald-300" : "bg-rose-950 border-rose-800 text-rose-300")}>{toast.m}</div>}
    </div>
  );
}

