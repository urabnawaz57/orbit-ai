"use client";

import React, { useState, useEffect, useMemo, useCallback, useRef } from "react";
import {
  ShieldCheck, Activity, Database, Users as UsersIcon, MessageCircle, CreditCard, Scale, LogOut,
  RefreshCw, Search, Eye, X, Check, Download, Copy, Loader2, AlertTriangle, Inbox, TrendingUp,
} from "lucide-react";

/* ---------------- palette ---------------- */
const C = {
  bg: "#111827", panel: "#1f2937", line: "#374151", line2: "#475569",
  ink: "#f8fafc", mute: "#cbd5e1", dim: "#a8b4c3",
  cyan: "#7dd3fc", teal: "#6ee7d2", violet: "#c4b5fd",
  emerald: "#6ee7b7", amber: "#fcd34d", rose: "#fda4af",
};
const CSS = `
.ftc-scroll::-webkit-scrollbar{width:10px;height:10px}
.ftc-scroll::-webkit-scrollbar-track{background:#111827}
.ftc-scroll::-webkit-scrollbar-thumb{background:#64748b;border-radius:99px;border:2px solid #111827}
.ftc-scroll{scrollbar-width:thin;scrollbar-color:#64748b #111827}
.ftc-thin::-webkit-scrollbar{width:6px;height:6px}
.ftc-thin::-webkit-scrollbar-thumb{background:#64748b;border-radius:99px}
@keyframes ftcRise{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:none}}
@keyframes ftcDraw{from{stroke-dashoffset:1400}to{stroke-dashoffset:0}}
.ftc-rise{animation:ftcRise .45s cubic-bezier(.2,.7,.3,1) both}
.ftc-draw{stroke-dasharray:1400;animation:ftcDraw 1.4s cubic-bezier(.3,.7,.3,1) both}
.ftc-card{background:#1f2937;border:1px solid #374151;border-radius:16px;transition:border-color .2s}
.ftc-card:hover{border-color:#64748b}
.ftc-row{transition:background .15s}
.ftc-row:hover{background:rgba(148,163,184,.08)}
.ftc-focus:focus-visible{outline:2px solid #7dd3fc;outline-offset:2px;border-radius:8px}
@media (prefers-reduced-motion:reduce){.ftc-rise,.ftc-draw{animation:none}}
`;

type Range = "daily" | "weekly" | "monthly";
type Status = "PASSED" | "WARNING" | "FAILED" | string;

const nf = (n: number) => (n || 0).toLocaleString("en-US");
const ago = (iso: string) => {
  const m = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (m < 60) return `${m} min ago`;
  if (m < 1440) return `${Math.floor(m / 60)}h ago`;
  return `${Math.floor(m / 1440)}d ago`;
};
const pill = (s: Status) =>
  s === "PASSED"
    ? { bg: "rgba(110,231,183,.12)", fg: C.emerald, bd: "rgba(110,231,183,.3)" }
    : s === "WARNING"
    ? { bg: "rgba(252,211,77,.12)", fg: C.amber, bd: "rgba(252,211,77,.3)" }
    : { bg: "rgba(253,164,175,.12)", fg: C.rose, bd: "rgba(253,164,175,.3)" };

function StatusPill({ s }: { s: Status }) {
  const p = pill(s);
  return (
    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10.5px] font-extrabold tracking-wide"
      style={{ background: p.bg, color: p.fg, border: `1px solid ${p.bd}` }}>
      {s === "PASSED" ? <Check className="w-3 h-3" /> : s === "WARNING" ? <AlertTriangle className="w-3 h-3" /> : <X className="w-3 h-3" />}
      {s}
    </span>
  );
}

/* ---------------- time buckets ---------------- */
function makeBuckets(range: Range) {
  const now = new Date();
  const out: { label: string; start: number; end: number }[] = [];
  if (range === "daily") {
    for (let i = 13; i >= 0; i--) {
      const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - i);
      out.push({ label: d.toLocaleDateString("en-US", { month: "short", day: "numeric" }), start: d.getTime(), end: d.getTime() + 864e5 });
    }
  } else if (range === "weekly") {
    for (let i = 11; i >= 0; i--) {
      const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - i * 7 - 6);
      out.push({ label: "w/c " + d.toLocaleDateString("en-US", { month: "short", day: "numeric" }), start: d.getTime(), end: d.getTime() + 7 * 864e5 });
    }
  } else {
    for (let i = 11; i >= 0; i--) {
      const d = new Date(now.getFullYear(), now.getMonth() - i, 1);
      out.push({ label: d.toLocaleDateString("en-US", { month: "short", year: "2-digit" }), start: d.getTime(), end: new Date(now.getFullYear(), now.getMonth() - i + 1, 1).getTime() });
    }
  }
  return out;
}
function seriesFrom(items: { t: number; bad?: boolean }[], buckets: ReturnType<typeof makeBuckets>) {
  const scans = buckets.map(() => 0);
  const caught = buckets.map(() => 0);
  items.forEach((it) => {
    const i = buckets.findIndex((b) => it.t >= b.start && it.t < b.end);
    if (i >= 0) { scans[i]++; if (it.bad) caught[i]++; }
  });
  return { scans, caught };
}
function growthPct(cur: number, prev: number) {
  if (!prev) return cur > 0 ? 100 : 0;
  return Math.round(((cur - prev) / prev) * 100);
}

/* ---------------- charts ---------------- */
function smooth(pts: [number, number][]) {
  if (pts.length < 2) return "";
  let d = `M ${pts[0][0]},${pts[0][1]}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[Math.max(0, i - 1)], p1 = pts[i], p2 = pts[i + 1], p3 = pts[Math.min(pts.length - 1, i + 2)];
    const c1: [number, number] = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
    const c2: [number, number] = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    d += ` C ${c1[0]},${c1[1]} ${c2[0]},${c2[1]} ${p2[0]},${p2[1]}`;
  }
  return d;
}
function GrowthChart({ labels, a, b, nameA, nameB }: { labels: string[]; a: number[]; b: number[]; nameA: string; nameB: string }) {
  const [hi, setHi] = useState<number | null>(null);
  const W = 720, H = 250, PL = 42, PR = 14, PT = 18, PB = 34;
  const max = Math.max(1, ...a, ...b);
  const n = labels.length;
  const x = (i: number) => PL + (i * (W - PL - PR)) / Math.max(n - 1, 1);
  const y = (v: number) => PT + (1 - v / max) * (H - PT - PB);
  const pa: [number, number][] = a.map((v, i) => [x(i), y(v)]);
  const pb: [number, number][] = b.map((v, i) => [x(i), y(v)]);
  const areaA = smooth(pa) + ` L ${x(n - 1)},${H - PB} L ${x(0)},${H - PB} Z`;
  const empty = a.every((v) => v === 0) && b.every((v) => v === 0);
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-[250px]" role="img" aria-label="Scan growth chart"
        onMouseLeave={() => setHi(null)}
        onMouseMove={(e) => {
          const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
          const px = ((e.clientX - r.left) / r.width) * W;
          const i = Math.round(((px - PL) / (W - PL - PR)) * (n - 1));
          setHi(Math.max(0, Math.min(n - 1, i)));
        }}>
        <defs>
          <linearGradient id="gA" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={C.cyan} stopOpacity=".34" /><stop offset="100%" stopColor={C.cyan} stopOpacity="0" />
          </linearGradient>
          <linearGradient id="gB" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={C.rose} stopOpacity=".22" /><stop offset="100%" stopColor={C.rose} stopOpacity="0" />
          </linearGradient>
        </defs>
        {[0, .25, .5, .75, 1].map((g) => (
          <g key={g}>
            <line x1={PL} x2={W - PR} y1={PT + g * (H - PT - PB)} y2={PT + g * (H - PT - PB)} stroke="#374151" strokeDasharray="4 6" />
            <text x={PL - 8} y={PT + g * (H - PT - PB) + 4} textAnchor="end" fontSize="10" fill={C.dim}>{nf(Math.round(max * (1 - g)))}</text>
          </g>
        ))}
        {!empty && (<>
          <path d={areaA} fill="url(#gA)" />
          <path d={areaA.replace(" Z", "") && smooth(pb) + ` L ${x(n - 1)},${H - PB} L ${x(0)},${H - PB} Z`} fill="url(#gB)" />
          <path className="ftc-draw" d={smooth(pa)} fill="none" stroke={C.cyan} strokeWidth="2.6" strokeLinecap="round" />
          <path className="ftc-draw" d={smooth(pb)} fill="none" stroke={C.rose} strokeWidth="2" strokeDasharray="1 0" strokeLinecap="round" opacity=".9" />
          {pa.map((p, i) => <circle key={i} cx={p[0]} cy={p[1]} r={hi === i ? 4.5 : 2.4} fill={C.cyan} stroke="#04121a" strokeWidth="1.4" />)}
          {pb.map((p, i) => <circle key={i} cx={p[0]} cy={p[1]} r={hi === i ? 4 : 2} fill={C.rose} stroke="#04121a" strokeWidth="1.2" />)}
        </>)}
        {hi !== null && <line x1={x(hi)} x2={x(hi)} y1={PT} y2={H - PB} stroke={C.cyan} strokeOpacity=".4" strokeDasharray="3 4" />}
        {labels.map((l, i) => (n <= 8 || i % 2 === 0 || i === n - 1) && (
          <text key={i} x={x(i)} y={H - 12} textAnchor="middle" fontSize="10" fontWeight={hi === i ? 800 : 600} fill={hi === i ? C.cyan : C.dim}>{l}</text>
        ))}
      </svg>
      {empty && (
        <div className="absolute inset-0 grid place-items-center">
          <p className="text-[12px] font-bold px-4 py-2 rounded-lg" style={{ color: C.dim, background: C.panel, border: `1px solid ${C.line}` }}>
            No scans recorded in this period yet
          </p>
        </div>
      )}
      {hi !== null && !empty && (
        <div className="absolute -top-2 pointer-events-none -translate-x-1/2 rounded-lg px-3 py-2 z-10"
          style={{ left: `${(x(hi) / W) * 100}%`, background: "#0d1c2e", border: `1px solid ${C.cyan}66`, boxShadow: "0 12px 30px -14px #000" }}>
          <p className="text-[11px] font-black text-white whitespace-nowrap">{labels[hi]}</p>
          <p className="text-[10.5px] whitespace-nowrap" style={{ color: C.cyan }}>{nameA}: {nf(a[hi])}</p>
          <p className="text-[10.5px] whitespace-nowrap" style={{ color: C.rose }}>{nameB}: {nf(b[hi])}</p>
        </div>
      )}
      <div className="flex items-center gap-4 mt-1 text-[11px] font-bold">
        <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-sm" style={{ background: C.cyan }} /><span style={{ color: C.mute }}>{nameA}</span></span>
        <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-sm" style={{ background: C.rose }} /><span style={{ color: C.mute }}>{nameB}</span></span>
      </div>
    </div>
  );
}
function Spark({ pts, color }: { pts: number[]; color: string }) {
  const max = Math.max(1, ...pts);
  const d = pts.map((v, i) => `${(i / Math.max(pts.length - 1, 1)) * 116 + 2},${30 - (v / max) * 24}`).join(" ");
  return (
    <svg viewBox="0 0 120 32" className="w-full h-8" preserveAspectRatio="none" aria-hidden="true">
      <polyline points={`2,31 ${d} 118,31`} fill={color} opacity=".14" />
      <polyline points={d} fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
function Donut({ pass, fail }: { pass: number; fail: number }) {
  const total = pass + fail || 1;
  const p = Math.round((pass / total) * 100);
  const r = 44, circ = 2 * Math.PI * r;
  return (
    <div className="relative w-[112px] h-[112px] shrink-0">
      <svg width="112" height="112" className="-rotate-90">
        <circle cx="56" cy="56" r={r} fill="none" stroke="#374151" strokeWidth="13" />
        <circle cx="56" cy="56" r={r} fill="none" stroke={C.emerald} strokeWidth="13" strokeDasharray={`${(p / 100) * circ} ${circ}`} style={{ transition: "stroke-dasharray .6s" }} />
        <circle cx="56" cy="56" r={r} fill="none" stroke={C.rose} strokeWidth="13" strokeDasharray={`${((100 - p) / 100) * circ} ${circ}`} strokeDashoffset={-(p / 100) * circ} style={{ transition: "all .6s" }} />
      </svg>
      <div className="absolute inset-0 grid place-items-center text-center">
        <div><p className="text-lg font-black text-white leading-none">{p}%</p><p className="text-[8.5px] font-bold tracking-wider mt-0.5" style={{ color: C.dim }}>PASS</p></div>
      </div>
    </div>
  );
}

function RangeToggle({ value, onChange }: { value: Range; onChange: (r: Range) => void }) {
  return (
    <div className="flex rounded-lg overflow-hidden" style={{ border: `1px solid ${C.line2}` }}>
      {(["daily", "weekly", "monthly"] as Range[]).map((r) => (
        <button key={r} onClick={() => onChange(r)}
          className="ftc-focus px-3 py-1.5 text-[11px] font-black capitalize transition-colors"
          style={{ background: value === r ? "#36566c" : "transparent", color: value === r ? "#f8fafc" : C.mute }}>
          {r}
        </button>
      ))}
    </div>
  );
}

function Empty({ msg }: { msg: string }) {
  return (
    <div className="py-14 grid place-items-center text-center">
      <Inbox className="w-8 h-8 mb-3" style={{ color: C.dim }} />
      <p className="text-[13px] font-bold" style={{ color: C.mute }}>{msg}</p>
    </div>
  );
}

/* ================= page ================= */
export default function AdminDashboard() {
  const [mounted, setMounted] = useState(false);
  const [key, setKey] = useState("");
  const [pw, setPw] = useState("");
  const [view, setView] = useState("overview");
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");

  const [users, setUsers] = useState<any[]>([]);
  const [stats, setStats] = useState<any>(null);
  const [trades, setTrades] = useState<any[]>([]);
  const [threads, setThreads] = useState<any[]>([]);
  const [payments, setPayments] = useState<any[]>([]);
  const [fetchedAt, setFetchedAt] = useState<number | null>(null);

  const [range, setRange] = useState<Range>("daily");
  const [q, setQ] = useState("");
  const [tFilter, setTFilter] = useState<"ALL" | "PASSED" | "WARNING" | "FAILED">("ALL");
  const [tPage, setTPage] = useState(1);
  const [uPage, setUPage] = useState(1);
  const [drawer, setDrawer] = useState<any>(null);
  const [openThread, setOpenThread] = useState<any>(null);
  const [msgs, setMsgs] = useState<any[]>([]);
  const [reply, setReply] = useState("");
  const [shot, setShot] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [busy, setBusy] = useState("");
  const pendingPaymentCount = useRef<number | null>(null);
  const PAGE = 8;
  const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
  const H = useCallback((token?: string) => ({
    "Content-Type": "application/json",
    ...(token && token !== "authenticated" ? { Authorization: `Bearer ${token}` } : {}),
  }) as Record<string, string>, []);

  useEffect(() => {
    let alive = true;
    const token = sessionStorage.getItem("falctrust_admin_token") || "";
    const expiresAt = Number(sessionStorage.getItem("falctrust_admin_expires_at") || 0);
    if (!token || expiresAt <= Date.now()) {
      sessionStorage.removeItem("falctrust_admin_token");
      sessionStorage.removeItem("falctrust_admin_expires_at");
      setMounted(true);
      return () => { alive = false; };
    }
    fetch(`${API}/api/admin/session`, { headers: H(token) })
      .then((response) => { if (alive) setKey(response.ok ? token : ""); })
      .catch(() => { if (alive) setKey(""); })
      .finally(() => { if (alive) setMounted(true); });
    return () => { alive = false; };
  }, [API, H]);
  useEffect(() => {
    if (!key || key === "authenticated") return;
    const expiresAt = Number(sessionStorage.getItem("falctrust_admin_expires_at") || 0);
    const timer = window.setTimeout(() => {
      sessionStorage.removeItem("falctrust_admin_token");
      sessionStorage.removeItem("falctrust_admin_expires_at");
      setKey("");
      setToast("Admin session expired. Sign in again.");
    }, Math.max(0, expiresAt - Date.now()));
    return () => window.clearTimeout(timer);
  }, [key]);
  useEffect(() => { if (toast) { const t = setTimeout(() => setToast(null), 3200); return () => clearTimeout(t); } }, [toast]);

  const load = useCallback(async (k: string, silent = false) => {
    if (!k) return;
    if (!silent) setLoading(true);
    setLoadError("");
    try {
      const [ov, tr, th, pa] = await Promise.all([
        fetch(`${API}/api/master-admin/overview`, { headers: H(k), credentials: "include" }),
        fetch(`${API}/api/master-admin/trades`, { headers: H(k), credentials: "include" }),
        fetch(`${API}/api/master-admin/support/threads`, { headers: H(k), credentials: "include" }),
        fetch(`${API}/api/master-admin/payments`, { headers: H(k), credentials: "include" }),
      ]);
      if (ov.status === 401 || tr.status === 401) { setKey(""); setLoading(false); return; }
      if (ov.ok) { const j = await ov.json(); setUsers(j.users || []); setStats(j.stats || null); }
      if (tr.ok) { const j = await tr.json(); setTrades(j.trades || []); }
      if (th.ok) { const j = await th.json(); setThreads(j.threads || []); }
      if (pa.ok) {
        const j = await pa.json();
        const paymentRows = j.payments || [];
        const pending = paymentRows.filter((payment: any) => payment.status === "pending").length;
        if (pendingPaymentCount.current !== null && pending > pendingPaymentCount.current) {
          setToast("New payment request submitted for approval.");
        }
        pendingPaymentCount.current = pending;
        setPayments(paymentRows);
      }
      setFetchedAt(Date.now());
    } catch { setLoadError("Cannot reach the backend. Check that the API is running, then press Refresh."); }
    setLoading(false);
  }, [API, H]);

  useEffect(() => { if (mounted && key) load(key, true); }, [mounted, key, load]);
  useEffect(() => {
    if (!key) return;
    const timer = window.setInterval(() => load(key, true), 8000);
    return () => window.clearInterval(timer);
  }, [key, load]);

  /* ---- derived, real data only ---- */
  const buckets = useMemo(() => makeBuckets(range), [range]);
  const tradePts = useMemo(() => trades.map((t) => ({ t: new Date(t.created_at || 0).getTime(), bad: t.status !== "PASSED" })), [trades]);
  const userPts = useMemo(() => users.map((u) => ({ t: new Date(u.created_at || 0).getTime() })), [users]);
  const { scans, caught } = useMemo(() => seriesFrom(tradePts, buckets), [tradePts, buckets]);
  const userSeries = useMemo(() => seriesFrom(userPts, buckets).scans, [userPts, buckets]);
  const windowTrades = useMemo(() => {
    const s = buckets[0].start, e = buckets[buckets.length - 1].end;
    return trades.filter((t) => { const x = new Date(t.created_at || 0).getTime(); return x >= s && x < e; });
  }, [trades, buckets]);
  const span = buckets[buckets.length - 1].end - buckets[0].start;
  const prevTrades = useMemo(() => trades.filter((t) => { const x = new Date(t.created_at || 0).getTime(); return x >= buckets[0].start - span && x < buckets[0].start; }), [trades, buckets, span]);
  const totalScans = useMemo(() => users.reduce((s, u) => s + (u.scans_used || 0), 0), [users]);
  const passed = windowTrades.filter((t) => t.status === "PASSED").length;
  const failed = windowTrades.length - passed;
  const topRules = useMemo(() => {
    const m = new Map<string, number>();
    windowTrades.forEach((t) => (t.masked_9_columns?.errors_detail || []).forEach((e: any) => m.set(e.field || e.type || "Discrepancy", (m.get(e.field || e.type) || 0) + 1)));
    const tot = Array.from(m.values()).reduce((a, b) => a + b, 0) || 1;
    return Array.from(m.entries()).map(([k, v]) => ({ name: k, pct: Math.round((v / tot) * 100) })).sort((a, b) => b.pct - a.pct).slice(0, 4);
  }, [windowTrades]);
  const topRoutes = useMemo(() => {
    const m = new Map<string, number>();
    windowTrades.forEach((t) => { const k = `${t.pol || "?"} → ${t.pod || "?"}`; m.set(k, (m.get(k) || 0) + 1); });
    return Array.from(m.entries()).map(([k, v]) => ({ route: k, n: v })).sort((a, b) => b.n - a.n).slice(0, 5);
  }, [windowTrades]);

  const filteredTrades = useMemo(() => {
    const n = q.trim().toLowerCase();
    return trades
      .filter((t) => (tFilter === "ALL" ? true : t.status === tFilter))
      .filter((t) => !n || [t.hashed_entity_id, t.user_email, t.pol, t.pod, t.hs_code, t.analysis_id].join(" ").toLowerCase().includes(n))
      .sort((a, b) => +new Date(b.created_at || 0) - +new Date(a.created_at || 0));
  }, [trades, q, tFilter]);
  const tPages = Math.max(1, Math.ceil(filteredTrades.length / PAGE));
  const tSlice = filteredTrades.slice((Math.min(tPage, tPages) - 1) * PAGE, Math.min(tPage, tPages) * PAGE);
  useEffect(() => { setTPage(1); }, [q, tFilter]);

  const filteredUsers = useMemo(() => {
    const n = q.trim().toLowerCase();
    return users.filter((u) => !n || [u.email, u.full_name].join(" ").toLowerCase().includes(n));
  }, [users, q]);
  const uPages = Math.max(1, Math.ceil(filteredUsers.length / PAGE));
  const uSlice = filteredUsers.slice((Math.min(uPage, uPages) - 1) * PAGE, Math.min(uPage, uPages) * PAGE);
  useEffect(() => { setUPage(1); }, [q]);

  const act = async (url: string, body: any, msg: string) => {
    setBusy(url);
    try {
      const r = await fetch(`${API}${url}`, { method: "POST", headers: H(key), body: JSON.stringify(body), credentials: "include" });
      const payload = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(payload.detail || `The action failed (${r.status}).`);
      if (url.includes("/payments/") && url.endsWith("/approve")) {
        const paymentId = url.split("/").at(-2);
        setPayments(current => current.map(payment =>
          payment.id === paymentId ? { ...payment, status: "approved" } : payment
        ));
      }
      setToast(msg);
      void load(key, true);
    } catch (error) {
      setToast(error instanceof Error ? error.message : "The action could not be completed.");
    }
    setBusy("");
  };
  const openTh = async (t: any) => {
    setOpenThread(t);
    try { const r = await fetch(`${API}/api/master-admin/support/threads/${t.id}/messages`, { headers: H(key), credentials: "include" }); if (r.ok) setMsgs((await r.json()).messages || []); } catch { setMsgs([]); }
  };
  const sendReply = async () => {
    if (!reply.trim() || !openThread) return;
    setBusy("reply");
    await fetch(`${API}/api/master-admin/support/threads/${openThread.id}/reply`, { method: "POST", headers: H(key), body: JSON.stringify({ body: reply }), credentials: "include" });
    setReply(""); openTh(openThread); load(key, true); setBusy("");
  };
  const exportCsv = () => {
    if (!filteredTrades.length) { setToast("Nothing to export"); return; }
    const head = "hashed_user_id,route,hs_code,status,risk,created_at\n";
    const body = filteredTrades.map((t) => [t.hashed_entity_id || t.analysis_id, `${t.pol}-${t.pod}`, t.hs_code, t.status, t.risk_score, t.created_at].join(",")).join("\n");
    const u = URL.createObjectURL(new Blob([head + body], { type: "text/csv" }));
    const a = document.createElement("a"); a.href = u; a.download = `falctrust-trades-${Date.now()}.csv`; a.click(); URL.revokeObjectURL(u);
    setToast(`Exported ${filteredTrades.length} rows`);
  };
  const loginAdmin = async () => {
    setBusy("admin-login");
    try {
      const response = await fetch(`${API}/api/admin/login`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        credentials: "include", body: JSON.stringify({ password: pw }),
      });
      if (!response.ok) throw new Error("Invalid password or admin service unavailable.");
      setPw("");
      const session = await response.json();
      if (!session.access_token || session.expires_in !== 1800) throw new Error("Admin session response is invalid.");
      sessionStorage.setItem("falctrust_admin_token", session.access_token);
      sessionStorage.setItem("falctrust_admin_expires_at", String(Date.now() + session.expires_in * 1000));
      setKey(session.access_token);
    } catch (error) {
      setToast(error instanceof Error ? error.message : "Admin sign-in failed.");
    } finally {
      setBusy("");
    }
  };

  if (!mounted) return <div className="fixed inset-0 z-[60]" style={{ background: C.bg }} />;
  if (!key)
    return (
      <div className="fixed inset-0 z-[60] grid place-items-center p-6" style={{ background: C.bg }}>
        <style>{CSS}</style>
        <div className="ftc-card w-full max-w-sm p-8 ftc-rise">
          <div className="flex items-center gap-2.5 mb-6"><ShieldCheck className="w-6 h-6" style={{ color: C.cyan }} /><h1 className="text-xl font-black text-white">MASTER ADMIN</h1></div>
          <input type="password" value={pw} onChange={(e) => setPw(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && pw && loginAdmin()}
            placeholder="Master password" className="ftc-focus w-full px-4 py-3 rounded-xl text-sm text-white outline-none mb-3"
            style={{ background: "#070f1c", border: `1px solid ${C.line2}` }} />
          <button onClick={loginAdmin} disabled={!pw || busy === "admin-login"}
            className="ftc-focus w-full py-3 rounded-xl text-sm font-black text-white disabled:opacity-40" style={{ background: "#36566c" }}>Unlock</button>
        </div>
      </div>
    );

  const NAV = [
    { id: "overview", label: "Overview", Icon: Activity },
    { id: "trades", label: "Trades", Icon: Database },
    { id: "users", label: "Users", Icon: UsersIcon },
    { id: "support", label: "Support", Icon: MessageCircle },
    { id: "upgrade", label: "Upgrade", Icon: CreditCard },
  ];

  const KPIS = [
    { t: "Total Exporters / Users", v: stats?.total ?? users.length, d: growthPct(userSeries.reduce((a, b) => a + b, 0), 0), c: C.cyan, sp: userSeries, note: "registered accounts" },
    { t: "Total Document Scans", v: totalScans, d: growthPct(scans.reduce((a, b) => a + b, 0), prevTrades.length), c: C.teal, sp: scans, note: "lifetime scans used" },
    { t: "AI Dataset Rows Stored", v: trades.length, d: growthPct(windowTrades.length, prevTrades.length), c: C.violet, sp: scans, note: "anonymized analysis rows" },
  ];

  return (
    <div className="fixed inset-0 z-[60] flex overflow-hidden" style={{ background: C.bg, color: C.ink }}>
      <style>{CSS}</style>

      {/* sidebar */}
      <aside className="hidden md:flex w-[236px] shrink-0 flex-col" style={{ background: "#1b2430", borderRight: `1px solid ${C.line}` }}>
        <div className="px-5 py-6 flex items-center gap-2.5">
          <ShieldCheck className="w-5 h-5" style={{ color: C.teal }} />
          <span className="text-[15px] font-black tracking-tight" style={{ color: C.teal }}>MASTER ADMIN</span>
        </div>
        <nav className="px-3 space-y-1.5 flex-1">
          {NAV.map((n) => {
            const on = view === n.id;
            return (
              <button key={n.id} onClick={() => { setView(n.id); setQ(""); }}
                className="ftc-focus w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-left"
                style={{ background: on ? "rgba(110,231,183,.12)" : "transparent", border: `1px solid ${on ? "rgba(110,231,183,.28)" : "transparent"}`, boxShadow: on ? "inset 3px 0 0 #6ee7b7" : "none" }}>
                <n.Icon className="w-4 h-4" style={{ color: on ? C.emerald : C.mute }} />
                <span className="text-[13px] font-bold" style={{ color: on ? "#fff" : C.mute }}>{n.label}</span>
              </button>
            );
          })}
          <a href="/admin/master/rules" className="w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl"
            style={{ border: "1px solid transparent" }}>
            <Scale className="w-4 h-4" style={{ color: C.mute }} />
            <span className="text-[13px] font-bold" style={{ color: C.mute }}>Rules</span>
          </a>
        </nav>
        <div className="p-3">
          <button onClick={async () => {
            await fetch(`${API}/api/admin/logout`, { method: "POST", headers: H(key) });
            sessionStorage.removeItem("falctrust_admin_token");
            sessionStorage.removeItem("falctrust_admin_expires_at");
            setKey("");
          }}
            className="ftc-focus w-full flex items-center justify-center gap-2 py-2.5 rounded-xl text-[12px] font-black"
            style={{ background: "rgba(253,164,175,.1)", border: "1px solid rgba(253,164,175,.3)", color: C.rose }}>
            <LogOut className="w-4 h-4" /> LOGOUT
          </button>
        </div>
      </aside>

      {/* main */}
      <div className="flex-1 overflow-y-auto ftc-scroll">
        {/* top bar */}
        <header className="sticky top-0 z-30 backdrop-blur-xl px-4 sm:px-6 py-3.5 flex items-center gap-3"
          style={{ background: "rgba(17,24,39,.96)", borderBottom: `1px solid ${C.line}` }}>
          <div className="md:hidden flex items-center gap-1">
            {NAV.map((n) => (
              <button key={n.id} onClick={() => setView(n.id)} className="ftc-focus p-2 rounded-lg"
                style={{ background: view === n.id ? "rgba(110,231,183,.12)" : "transparent", color: view === n.id ? C.emerald : C.mute }}>
                <n.Icon className="w-4 h-4" />
              </button>
            ))}
          </div>
          <h1 className="text-[17px] font-black text-white capitalize flex-1 truncate">{view}</h1>
          {(view === "trades" || view === "users") && (
            <div className="relative hidden sm:block w-[260px]">
              <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2" style={{ color: C.dim }} />
              <input value={q} onChange={(e) => setQ(e.target.value)}
                placeholder={view === "trades" ? "Search hash ID, route, HS code…" : "Search email or name…"}
                className="ftc-focus w-full pl-9 pr-3 py-2 rounded-xl text-[12px] text-white outline-none"
                style={{ background: C.panel, border: `1px solid ${C.line2}` }} />
            </div>
          )}
          <span className="text-[10.5px] font-bold hidden lg:block" style={{ color: C.dim }}>
            {fetchedAt ? `Data loaded ${new Date(fetchedAt).toLocaleTimeString("en-US")}` : "No data loaded"}
          </span>
          <button onClick={() => load(key)} className="ftc-focus p-2 rounded-xl" style={{ border: `1px solid ${C.line2}`, color: C.mute }} title="Refresh">
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
          </button>
        </header>

        <main className="p-4 sm:p-6 space-y-5 pb-16 max-w-[1500px] mx-auto">
          {loadError && (
            <div className="ftc-card p-4 flex items-center gap-3" style={{ borderColor: "rgba(244,63,94,.4)" }}>
              <AlertTriangle className="w-4 h-4 shrink-0" style={{ color: C.rose }} />
              <p className="text-[12.5px] font-bold flex-1" style={{ color: C.rose }}>{loadError}</p>
              <button onClick={() => load(key)} className="ftc-focus px-3 py-1.5 rounded-lg text-[11px] font-black" style={{ border: `1px solid ${C.line2}`, color: C.mute }}>Retry</button>
            </div>
          )}
          {loading && (
            <div className="flex items-center gap-2 text-[12px]" style={{ color: C.dim }}><Loader2 className="w-4 h-4 animate-spin" /> Loading real data…</div>
          )}

          {/* ============ OVERVIEW ============ */}
          {view === "overview" && (<>
            <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
              {KPIS.map((k, i) => (
                <div key={k.t} className="ftc-card p-4 ftc-rise" style={{ animationDelay: `${i * 60}ms` }}>
                  <div className="flex items-start justify-between">
                    <p className="text-[12px] font-bold" style={{ color: C.mute }}>{k.t}</p>
                    <span className="px-2 py-0.5 rounded-md text-[10px] font-black flex items-center gap-1"
                      style={{ background: k.d >= 0 ? "rgba(110,231,183,.12)" : "rgba(253,164,175,.12)", color: k.d >= 0 ? C.emerald : C.rose }}>
                      <TrendingUp className={`w-3 h-3 ${k.d < 0 ? "rotate-180" : ""}`} />{k.d >= 0 ? "+" : ""}{k.d}%
                    </span>
                  </div>
                  <p className="text-[28px] font-black text-white leading-none mt-2 tabular-nums">{nf(k.v)}</p>
                  <p className="text-[10.5px] mt-1" style={{ color: C.dim }}>{k.note} · this {range.replace("ly", "")} period</p>
                  <div className="mt-2"><Spark pts={k.sp} color={k.c} /></div>
                </div>
              ))}
              <div className="ftc-card p-4 ftc-rise flex items-center gap-4" style={{ animationDelay: "240ms" }}>
                <Donut pass={passed} fail={failed} />
                <div className="space-y-1.5 text-[12px]">
                  <p className="font-bold" style={{ color: C.mute }}>Pass vs Discrepancy</p>
                  <p className="flex items-center gap-2"><span className="w-2 h-2 rounded-full" style={{ background: C.emerald }} />Pass <b className="text-white">{passed}</b></p>
                  <p className="flex items-center gap-2"><span className="w-2 h-2 rounded-full" style={{ background: C.rose }} />Fail <b className="text-white">{failed}</b></p>
                </div>
              </div>
            </div>

            <div className="ftc-card p-5 ftc-rise">
              <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
                <div>
                  <h2 className="text-[16px] font-black text-white">Scan Growth vs Discrepancies Caught</h2>
                  <p className="text-[11px] mt-0.5" style={{ color: C.dim }}>Upward trend of analyses run and issues flagged, per {range === "daily" ? "day" : range === "weekly" ? "week" : "month"}</p>
                </div>
                <RangeToggle value={range} onChange={setRange} />
              </div>
              <GrowthChart labels={buckets.map((b) => b.label)} a={scans} b={caught} nameA="Scans" nameB="Discrepancies" />
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <div className="ftc-card p-5">
                <h2 className="text-[15px] font-black text-white mb-4">Top Discrepancy Rules</h2>
                {topRules.length ? topRules.map((r, i) => (
                  <div key={r.name} className="mb-3">
                    <div className="flex justify-between text-[12px]"><span className="font-bold text-white">{r.name}</span><b style={{ color: [C.cyan, C.amber, C.violet, C.rose][i] }}>{r.pct}%</b></div>
                    <div className="h-1.5 rounded-full mt-1.5" style={{ background: "#374151" }}>
                      <div className="h-full rounded-full" style={{ width: `${r.pct}%`, background: [C.cyan, C.amber, C.violet, C.rose][i] }} />
                    </div>
                  </div>
                )) : <Empty msg="No discrepancies in this period" />}
              </div>
              <div className="ftc-card p-5">
                <h2 className="text-[15px] font-black text-white mb-4">Busiest Trade Routes</h2>
                {topRoutes.length ? topRoutes.map((r) => (
                  <div key={r.route} className="mb-3">
                    <div className="flex justify-between text-[12px]"><span className="font-bold text-white">{r.route}</span><b style={{ color: C.cyan }}>{r.n}</b></div>
                    <div className="h-1.5 rounded-full mt-1.5" style={{ background: "#374151" }}>
                      <div className="h-full rounded-full" style={{ width: `${(r.n / topRoutes[0].n) * 100}%`, background: C.emerald }} />
                    </div>
                  </div>
                )) : <Empty msg="No routes in this period" />}
              </div>
            </div>

            <div className="ftc-card overflow-hidden">
              <div className="px-5 py-4 flex items-center justify-between" style={{ borderBottom: `1px solid ${C.line}` }}>
                <h2 className="text-[15px] font-black text-white">Latest Scans</h2>
                <button onClick={() => setView("trades")} className="ftc-focus text-[11.5px] font-black" style={{ color: C.cyan }}>Open Trades →</button>
              </div>
              {trades.length ? (
                <div className="overflow-x-auto">
                  <table className="w-full text-[12.5px] min-w-[640px]">
                    <thead><tr style={{ background: C.panel }}>
                      {["Hashed User", "Route", "HS Code", "Status", "Time"].map((h) => <th key={h} className="text-left px-4 py-2.5 text-[10px] font-black tracking-wider" style={{ color: C.dim }}>{h}</th>)}
                    </tr></thead>
                    <tbody>{trades.slice(0, 5).map((t, i) => (
                      <tr key={i} className="ftc-row cursor-pointer" style={{ borderTop: `1px solid ${C.line}` }} onClick={() => setDrawer(t)}>
                        <td className="px-4 py-2.5 font-mono font-bold" style={{ color: C.cyan }}>{String(t.hashed_entity_id || t.analysis_id).slice(0, 12)}…</td>
                        <td className="px-4 py-2.5 font-bold text-white">{t.pol} → {t.pod}</td>
                        <td className="px-4 py-2.5 font-mono" style={{ color: C.mute }}>{t.hs_code}</td>
                        <td className="px-4 py-2.5"><StatusPill s={t.status} /></td>
                        <td className="px-4 py-2.5" style={{ color: C.dim }}>{ago(t.created_at)}</td>
                      </tr>))}</tbody>
                  </table>
                </div>
              ) : <Empty msg="No scans recorded yet" />}
            </div>
          </>)}

          {/* ============ TRADES ============ */}
          {view === "trades" && (<>
            <div className="flex flex-wrap items-center gap-2">
              {(["ALL", "PASSED", "WARNING", "FAILED"] as const).map((f) => (
                <button key={f} onClick={() => setTFilter(f)} className="ftc-focus px-3 py-1.5 rounded-full text-[11px] font-black"
                  style={{ background: tFilter === f ? `${pill(f === "ALL" ? "PASSED" : f).bg}` : "transparent", color: tFilter === f ? pill(f === "ALL" ? "PASSED" : f).fg : C.mute, border: `1px solid ${tFilter === f ? pill(f === "ALL" ? "PASSED" : f).bd : C.line2}` }}>
                  {f} · {f === "ALL" ? trades.length : trades.filter((t) => t.status === f).length}
                </button>
              ))}
              <div className="flex-1" />
              <button onClick={exportCsv} className="ftc-focus px-3 py-1.5 rounded-lg text-[11px] font-bold flex items-center gap-1.5" style={{ border: `1px solid ${C.line2}`, color: C.mute }}>
                <Download className="w-3.5 h-3.5" /> Export CSV
              </button>
            </div>
            <div className="sm:hidden relative">
              <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2" style={{ color: C.dim }} />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search hash ID, route, HS code…"
                className="ftc-focus w-full pl-9 pr-3 py-2.5 rounded-xl text-[12px] text-white outline-none" style={{ background: "#08111f", border: `1px solid ${C.line2}` }} />
            </div>
            <div className="ftc-card overflow-hidden">
              {tSlice.length ? (
                <div className="overflow-x-auto">
                  <table className="w-full text-[12.5px] min-w-[760px]">
                    <thead><tr style={{ background: "#08111f" }}>
                      {["#", "Hashed User", "Route", "HS Code", "Risk", "Status", "Time", ""].map((h, i) => <th key={i} className="text-left px-4 py-2.5 text-[10px] font-black tracking-wider" style={{ color: C.dim }}>{h}</th>)}
                    </tr></thead>
                    <tbody>{tSlice.map((t, i) => (
                      <tr key={i} className="ftc-row" style={{ borderTop: `1px solid ${C.line}` }}>
                        <td className="px-4 py-3 tabular-nums" style={{ color: C.dim }}>{(Math.min(tPage, tPages) - 1) * PAGE + i + 1}</td>
                        <td className="px-4 py-3 font-mono font-bold" style={{ color: "#a5f3fc" }} title={t.verification_hash || ""}>{String(t.hashed_entity_id || t.analysis_id).slice(0, 14)}…</td>
                        <td className="px-4 py-3 font-bold text-white whitespace-nowrap">{t.pol} → {t.pod}</td>
                        <td className="px-4 py-3 font-mono" style={{ color: C.mute }}>{t.hs_code}</td>
                        <td className="px-4 py-3 tabular-nums font-bold" style={{ color: t.risk_score > 50 ? "#fb7185" : C.mute }}>{t.risk_score}</td>
                        <td className="px-4 py-3"><StatusPill s={t.status} /></td>
                        <td className="px-4 py-3 whitespace-nowrap" style={{ color: C.dim }}>{ago(t.created_at)}</td>
                        <td className="px-4 py-3"><button onClick={() => setDrawer(t)} className="ftc-focus px-2.5 py-1 rounded-lg text-[11px] font-black inline-flex items-center gap-1" style={{ background: "rgba(34,211,238,.12)", color: C.cyan }}><Eye className="w-3 h-3" /> View</button></td>
                      </tr>))}</tbody>
                  </table>
                </div>
              ) : <Empty msg={q || tFilter !== "ALL" ? "No trades match this search or filter" : "No trades recorded yet"} />}
              <div className="flex items-center justify-between px-4 py-3" style={{ borderTop: `1px solid ${C.line}`, background: "#08111f" }}>
                <p className="text-[11px]" style={{ color: C.dim }}>Showing {tSlice.length ? (Math.min(tPage, tPages) - 1) * PAGE + 1 : 0}–{(Math.min(tPage, tPages) - 1) * PAGE + tSlice.length} of {nf(filteredTrades.length)}</p>
                <div className="flex gap-1.5">
                  <button onClick={() => setTPage(Math.max(1, tPage - 1))} disabled={tPage === 1} className="ftc-focus px-2.5 py-1.5 rounded-lg text-[11px] font-bold disabled:opacity-30" style={{ border: `1px solid ${C.line2}`, color: C.mute }}>Prev</button>
                  <span className="px-2.5 py-1.5 text-[11px] font-black" style={{ color: C.cyan }}>{Math.min(tPage, tPages)} / {tPages}</span>
                  <button onClick={() => setTPage(Math.min(tPages, tPage + 1))} disabled={tPage >= tPages} className="ftc-focus px-2.5 py-1.5 rounded-lg text-[11px] font-bold disabled:opacity-30" style={{ border: `1px solid ${C.line2}`, color: C.mute }}>Next</button>
                </div>
              </div>
            </div>
          </>)}

          {/* ============ USERS ============ */}
          {view === "users" && (
            <div className="ftc-card overflow-hidden">
              {uSlice.length ? (
                <div className="overflow-x-auto">
                  <table className="w-full text-[12.5px] min-w-[720px]">
                    <thead><tr style={{ background: "#08111f" }}>
                      {["User", "Plan", "Scans used", "Status", "Actions"].map((h) => <th key={h} className="text-left px-4 py-2.5 text-[10px] font-black tracking-wider" style={{ color: C.dim }}>{h}</th>)}
                    </tr></thead>
                    <tbody>{uSlice.map((u) => (
                      <tr key={u.id} className="ftc-row" style={{ borderTop: `1px solid ${C.line}` }}>
                        <td className="px-4 py-3"><p className="font-bold text-white">{u.full_name || u.email}</p><p className="text-[11px]" style={{ color: C.dim }}>{u.email}</p></td>
                        <td className="px-4 py-3">
                          <select value={u.plan || "free"} disabled={busy === `/api/master-admin/users/${u.id}/plan`}
                            onChange={(e) => act(`/api/master-admin/users/${u.id}/plan`, { plan: e.target.value }, "Plan updated")}
                            className="ftc-focus px-2 py-1.5 rounded-lg text-[11.5px] font-bold outline-none" style={{ background: "#08111f", border: `1px solid ${C.line2}`, color: C.mute }}>
                            {["free", "basic", "pro", "business", "annual_pro"].map((p) => <option key={p} value={p}>{p}</option>)}
                          </select>
                        </td>
                        <td className="px-4 py-3 tabular-nums font-bold text-white">{u.scans_used ?? 0} / {u.scans_limit ?? 50}</td>
                        <td className="px-4 py-3">{u.is_blocked ? <StatusPill s="FAILED" /> : <StatusPill s="PASSED" />}</td>
                        <td className="px-4 py-3">
                          <button onClick={() => act(`/api/master-admin/users/${u.id}/block`, { blocked: !u.is_blocked, reason: "admin" }, u.is_blocked ? "User unblocked" : "User blocked")}
                            disabled={busy === `/api/master-admin/users/${u.id}/block`}
                            className="ftc-focus px-3 py-1.5 rounded-lg text-[11px] font-black"
                            style={{ background: u.is_blocked ? "rgba(16,185,129,.12)" : "rgba(244,63,94,.1)", color: u.is_blocked ? "#34d399" : "#fb7185", border: `1px solid ${u.is_blocked ? "rgba(16,185,129,.35)" : "rgba(244,63,94,.35)"}` }}>
                            {u.is_blocked ? "Unblock" : "Block"}
                          </button>
                        </td>
                      </tr>))}</tbody>
                  </table>
                </div>
              ) : <Empty msg={q ? "No users match this search" : "No users yet"} />}
              <div className="flex items-center justify-between px-4 py-3" style={{ borderTop: `1px solid ${C.line}`, background: "#08111f" }}>
                <p className="text-[11px]" style={{ color: C.dim }}>Showing {uSlice.length ? (Math.min(uPage, uPages) - 1) * PAGE + 1 : 0}–{(Math.min(uPage, uPages) - 1) * PAGE + uSlice.length} of {nf(filteredUsers.length)}</p>
                <div className="flex gap-1.5">
                  <button onClick={() => setUPage(Math.max(1, uPage - 1))} disabled={uPage === 1} className="ftc-focus px-2.5 py-1.5 rounded-lg text-[11px] font-bold disabled:opacity-30" style={{ border: `1px solid ${C.line2}`, color: C.mute }}>Prev</button>
                  <span className="px-2.5 py-1.5 text-[11px] font-black" style={{ color: C.cyan }}>{Math.min(uPage, uPages)} / {uPages}</span>
                  <button onClick={() => setUPage(Math.min(uPages, uPage + 1))} disabled={uPage >= uPages} className="ftc-focus px-2.5 py-1.5 rounded-lg text-[11px] font-bold disabled:opacity-30" style={{ border: `1px solid ${C.line2}`, color: C.mute }}>Next</button>
                </div>
              </div>
            </div>
          )}

          {/* ============ SUPPORT ============ */}
          {view === "support" && (
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
              <div className="ftc-card p-3 space-y-2 lg:col-span-1 max-h-[70vh] overflow-y-auto ftc-thin">
                {threads.length ? threads.map((t) => (
                  <button key={t.id} onClick={() => openTh(t)} className="ftc-focus w-full text-left p-3 rounded-xl"
                    style={{ background: openThread?.id === t.id ? "rgba(34,211,238,.1)" : "#08111f", border: `1px solid ${openThread?.id === t.id ? "rgba(34,211,238,.4)" : C.line}` }}>
                    <div className="flex justify-between gap-2"><p className="text-[12.5px] font-bold text-white truncate">{t.user_name}</p>{t.unread_admin > 0 && <span className="shrink-0 w-4.5 h-4.5 px-1.5 rounded-full grid place-items-center text-[9.5px] font-black text-[#04121a]" style={{ background: C.cyan }}>{t.unread_admin}</span>}</div>
                    <p className="text-[11px] truncate mt-1" style={{ color: C.dim }}>{t.last?.body || t.subject}</p>
                  </button>
                )) : <Empty msg="No conversations yet" />}
              </div>
              <div className="ftc-card p-4 lg:col-span-2 flex flex-col max-h-[70vh]">
                {!openThread ? <Empty msg="Select a conversation" /> : (<>
                  <div className="pb-3 mb-3" style={{ borderBottom: `1px solid ${C.line}` }}>
                    <p className="text-[14px] font-black text-white">{openThread.user_name}</p>
                    <p className="text-[11.5px]" style={{ color: C.dim }}>{openThread.subject}</p>
                  </div>
                  <div className="flex-1 overflow-y-auto ftc-thin space-y-2 pr-1">
                    {msgs.map((m) => (
                      <div key={m.id} className="max-w-[80%] p-3 rounded-2xl text-[12.5px]"
                        style={m.sender === "admin" ? { marginLeft: "auto", background: "rgba(34,211,238,.16)", color: C.ink } : { background: "#08111f", border: `1px solid ${C.line}`, color: C.mute }}>
                        {m.attachment_url && <a href={m.attachment_url} target="_blank" rel="noreferrer"><img src={m.attachment_url} alt="Customer support attachment" className="mb-2 max-h-56 rounded-lg object-contain" /></a>}
                        {m.body}<p className="text-[9.5px] opacity-60 mt-1">{ago(m.created_at)}</p>
                      </div>))}
                    {!msgs.length && <Empty msg="No messages yet" />}
                  </div>
                  <div className="flex gap-2 pt-3">
                    <input value={reply} onChange={(e) => setReply(e.target.value)} onKeyDown={(e) => e.key === "Enter" && sendReply()} placeholder="Type a reply…"
                      className="ftc-focus flex-1 px-4 py-2.5 rounded-xl text-[12.5px] text-white outline-none" style={{ background: "#08111f", border: `1px solid ${C.line2}` }} />
                    <button onClick={sendReply} disabled={!reply.trim() || busy === "reply"} className="ftc-focus px-4 rounded-xl text-[12px] font-black text-[#04121a] disabled:opacity-40" style={{ background: "linear-gradient(90deg,#22d3ee,#2dd4bf)" }}>Send</button>
                  </div>
                </>)}
              </div>
            </div>
          )}

          {/* ============ UPGRADE ============ */}
          {view === "upgrade" && (
            <div className="space-y-3">
              {payments.length ? payments.map((p) => (
                <div key={p.id} className="ftc-card p-4 flex flex-wrap items-center gap-4">
                  <div className="flex-1 min-w-[220px]">
                    <p className="text-[13.5px] font-bold text-white">{p.user_email} · <span style={{ color: C.cyan }}>{p.plan_name}</span> · PKR {nf(p.amount_pkr || 0)}</p>
                    <p className="text-[11px] mt-1" style={{ color: C.dim }}>{p.method} · TID <span className="font-mono" style={{ color: C.mute }}>{p.transaction_id}</span> · {ago(p.created_at)}</p>
                  </div>
                  {p.screenshot && <button onClick={() => setShot(p.screenshot)} className="ftc-focus px-3 py-1.5 rounded-lg text-[11px] font-black" style={{ border: `1px solid ${C.line2}`, color: C.cyan }}>Screenshot</button>}
                  <StatusPill s={p.status === "approved" ? "PASSED" : p.status === "rejected" ? "FAILED" : "WARNING"} />
                  {p.status === "pending" && (<>
                    <button onClick={() => act(`/api/master-admin/payments/${p.id}/approve`, {}, "Package activated")} disabled={busy.includes(p.id)}
                      className="ftc-focus px-4 py-2 rounded-xl text-[11.5px] font-black text-[#04121a]" style={{ background: "linear-gradient(90deg,#10b981,#2dd4bf)" }}>Activate</button>
                    <button onClick={() => act(`/api/master-admin/payments/${p.id}/reject`, { note: "Not verified" }, "Payment rejected")} disabled={busy.includes(p.id)}
                      className="ftc-focus px-4 py-2 rounded-xl text-[11.5px] font-black" style={{ background: "rgba(244,63,94,.1)", color: "#fb7185", border: "1px solid rgba(244,63,94,.35)" }}>Reject</button>
                  </>)}
                </div>
              )) : <div className="ftc-card"><Empty msg="No payment requests yet" /></div>}
            </div>
          )}
        </main>
      </div>

      {/* trade drawer */}
      {drawer && (
        <>
          <div className="fixed inset-0 z-40 bg-black/70" onClick={() => setDrawer(null)} />
          <aside className="fixed inset-y-0 right-0 z-50 w-full sm:w-[420px] overflow-y-auto ftc-scroll" style={{ background: "#0a1220", borderLeft: `1px solid ${C.line2}` }}>
            <div className="sticky top-0 flex items-center justify-between px-5 py-4" style={{ background: "#0a1220", borderBottom: `1px solid ${C.line}` }}>
              <div><p className="text-[10px] font-black tracking-wider" style={{ color: C.dim }}>SCAN DETAIL</p><StatusPill s={drawer.status} /></div>
              <button onClick={() => setDrawer(null)} className="ftc-focus p-2 rounded-lg" style={{ border: `1px solid ${C.line2}`, color: C.mute }}><X className="w-4 h-4" /></button>
            </div>
            <div className="p-5 space-y-3">
              <div className="rounded-xl p-4" style={{ background: "#08111f", border: `1px solid ${C.line}` }}>
                <p className="text-[18px] font-black text-white">{drawer.pol} → {drawer.pod}</p>
                <p className="text-[11px] mt-1" style={{ color: C.dim }}>{drawer.user_email} · {ago(drawer.created_at)}</p>
              </div>
              <div className="grid grid-cols-2 gap-2.5">
                {[["HS Code", drawer.hs_code], ["Risk Score", drawer.risk_score], ["Value Tier", drawer.value_tier], ["Currency", drawer.currency], ["Incoterms", drawer.incoterms], ["Shipping Line", drawer.shipping_line]].map(([l, v]) => (
                  <div key={String(l)} className="rounded-xl p-3" style={{ background: "#08111f", border: `1px solid ${C.line}` }}>
                    <p className="text-[9px] font-black tracking-wider" style={{ color: C.dim }}>{String(l).toUpperCase()}</p>
                    <p className="text-[12.5px] font-bold text-white mt-0.5 break-words">{String(v ?? "—")}</p>
                  </div>))}
              </div>
              <div className="rounded-xl p-3.5" style={{ background: "#08111f", border: `1px solid ${C.line}` }}>
                <p className="text-[9px] font-black tracking-wider mb-1" style={{ color: C.dim }}>VERIFICATION HASH</p>
                <div className="flex items-center gap-2">
                  <p className="font-mono text-[10.5px] break-all flex-1" style={{ color: C.mute }}>{drawer.verification_hash || "—"}</p>
                  <button onClick={() => { navigator.clipboard?.writeText(drawer.verification_hash || ""); setToast("Hash copied"); }} className="ftc-focus p-1.5 rounded-lg" style={{ border: `1px solid ${C.line2}`, color: C.cyan }}><Copy className="w-3.5 h-3.5" /></button>
                </div>
              </div>
              {(drawer.masked_9_columns?.errors_detail || []).length > 0 && (
                <div>
                  <p className="text-[9px] font-black tracking-wider mb-2" style={{ color: C.dim }}>DISCREPANCIES</p>
                  {(drawer.masked_9_columns.errors_detail || []).map((e: any, i: number) => (
                    <div key={i} className="flex items-center justify-between gap-2 rounded-lg px-3 py-2 mb-1.5" style={{ background: "#08111f", border: `1px solid ${C.line}` }}>
                      <span className="text-[12px] font-bold text-white">{e.field}: {e.message}</span>
                      <StatusPill s={e.type === "CRITICAL_FAIL" ? "FAILED" : "WARNING"} />
                    </div>))}
                </div>
              )}
            </div>
          </aside>
        </>
      )}

      {shot && <div className="fixed inset-0 z-[70] bg-black/85 grid place-items-center p-6" onClick={() => setShot(null)}><img src={shot} alt="Payment proof" className="max-h-[85vh] rounded-xl" /></div>}
      {toast && (
        <div className="fixed bottom-5 left-1/2 -translate-x-1/2 z-[80] px-4 py-3 rounded-xl ftc-rise flex items-center gap-2"
          style={{ background: "#0c1a2b", border: `1px solid ${C.cyan}55` }}>
          <Check className="w-4 h-4" style={{ color: C.cyan }} /><span className="text-[12.5px] font-bold text-white">{toast}</span>
        </div>
      )}
    </div>
  );
}