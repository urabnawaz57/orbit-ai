"use client";
import React, { useState, useEffect } from "react";
import { FileText, ShieldAlert, Clock, Activity, Search, AlertTriangle, Lock, Copy, Check, Filter, ChevronDown, ChevronUp, RotateCcw } from "lucide-react";
import { AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, PieChart, Pie, Cell, Legend } from "recharts";
import Link from "next/link";

interface DashboardStats { totalScans: number; blockedRisks: number; savedHours: number; avgConfidence: number; }
interface ChartDataPoint { name: string; scans: number; }
interface PieDataPoint { name: string; value: number; color: string; }
interface ActivityRecord { id: string; date: string; invoiceNo: string; buyer: string; status: "PASS" | "FAIL" | "REVIEW"; riskScore: number; }
type StatusFilter = "ALL" | "PASSED" | "REVIEW" | "FAILED";
type RiskBand = "ALL" | "HIGH" | "MED" | "LOW";
type DateRange = "ALL" | "7" | "30";
type SortKey = "NEW" | "OLD" | "RISK_DESC" | "RISK_ASC";

const normStatus = (s: string) => { const u = (s || "").toUpperCase(); if (u === "PASS" || u === "PASSED") return "PASSED"; if (u === "FAIL" || u === "FAILED") return "FAILED"; if (u === "REVIEW" || u === "WARN" || u === "WARNING" || u === "WARNINGS") return "REVIEW"; return u; };
const refLabel = (v: string) => { const t = (v || "").trim(); if (!t) return "—"; return /^[0-9a-f]{8}$/i.test(t) ? `REF-${t.toUpperCase()}` : t; };
const buyerLabel = (b: string) => { const t = (b || "").trim(); return !t || t === "[BUYER_NAME]" ? "Masked buyer" : t; };
const riskClass = (n: number) => n > 70 ? "text-rose-600" : n > 30 ? "text-amber-600" : "text-emerald-600";
const riskBandOf = (n: number) => n > 70 ? "HIGH" : n > 30 ? "MED" : "LOW";
const selCls = "w-full sm:w-auto px-3 py-2 border border-slate-200 rounded-xl text-xs font-semibold text-slate-600 bg-white focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-transparent transition-all";
const scrollCls = "[scrollbar-width:thin] [scrollbar-color:#cbd5e1_transparent]";

export default function DashboardPage() {
  const [stats, setStats] = useState<DashboardStats>({ totalScans: 0, blockedRisks: 0, savedHours: 0, avgConfidence: 0 });
  const [chartData, setChartData] = useState<ChartDataPoint[]>([]);
  const [pieData, setPieData] = useState<PieDataPoint[]>([
    { name: "Passed", value: 0, color: "#10b981" },
    { name: "Warnings", value: 0, color: "#f59e0b" },
    { name: "Failures", value: 0, color: "#ef4444" },
  ]);
  const [recentActivity, setRecentActivity] = useState<ActivityRecord[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("ALL");
  const [riskBand, setRiskBand] = useState<RiskBand>("ALL");
  const [dateRange, setDateRange] = useState<DateRange>("ALL");
  const [sortKey, setSortKey] = useState<SortKey>("NEW");
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [copiedId, setCopiedId] = useState<string | null>(null);

  useEffect(() => {
    const fetchDashboardData = async () => {
      setIsLoading(true);
      setFetchError(null);
      try {
        const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
        const res = await fetch(`${backendUrl}/api/dashboard-stats`, {
          method: "GET",
          headers: await (async () => {
            const { createBrowserClient } = await import("@supabase/ssr");
            const sb = createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
            const { data: { session } } = await sb.auth.getSession();
            return { "Content-Type": "application/json", ...(session?.access_token ? { Authorization: `Bearer ${session.access_token}` } : {}) };
          })()
        });
        if (!res.ok) throw new Error("Failed to fetch dashboard data");
        const data = await res.json();
        setStats(data.stats || { totalScans: 0, blockedRisks: 0, savedHours: 0, avgConfidence: 0 });
        setChartData(data.chartData || [
          { name: "Mon", scans: 0 }, { name: "Tue", scans: 0 }, { name: "Wed", scans: 0 },
          { name: "Thu", scans: 0 }, { name: "Fri", scans: 0 }, { name: "Sat", scans: 0 }, { name: "Sun", scans: 0 },
        ]);
        setPieData((data.pieData || []).map((p: any) => ({ ...p, color: p.color || (p.name === "Passed" ? "#10b981" : p.name === "Warnings" ? "#f59e0b" : "#ef4444") })) || [
          { name: "Passed", value: 0, color: "#10b981" },
          { name: "Warnings", value: 0, color: "#f59e0b" },
          { name: "Failures", value: 0, color: "#ef4444" },
        ]);
        setRecentActivity((data.recentActivity || []).map((r: any) => ({
          ...r,
          invoiceNo: r.invoiceNo ?? r.invoice_no ?? "",
          riskScore: r.riskScore ?? r.risk_score ?? 0,
        })));
        setPieData((prev) => prev.map((p) => ({ ...p, color: p.color || (p.name === "Passed" ? "#10b981" : p.name === "Warnings" ? "#f59e0b" : "#ef4444") })));
      } catch (error: any) {
        console.error("Dashboard Error:", error);
        setStats({ totalScans: 0, blockedRisks: 0, savedHours: 0, avgConfidence: 0 });
        setChartData([
          { name: "Mon", scans: 0 }, { name: "Tue", scans: 0 }, { name: "Wed", scans: 0 },
          { name: "Thu", scans: 0 }, { name: "Fri", scans: 0 }, { name: "Sat", scans: 0 }, { name: "Sun", scans: 0 },
        ]);
        setRecentActivity([]);
      } finally { setIsLoading(false); }
    };
    fetchDashboardData();
  }, []);

  const getStatusBadge = (status: string) => {
    switch ((status || "").toUpperCase()) {
      case "PASSED": return "bg-emerald-50 text-emerald-700 border-emerald-200";
      case "FAILED": return "bg-rose-50 text-rose-700 border-rose-200";
      case "PASS": return "bg-emerald-50 text-emerald-700 border-emerald-200";
      case "FAIL": return "bg-rose-50 text-rose-700 border-rose-200";
      case "REVIEW": return "bg-amber-50 text-amber-700 border-amber-200";
      default: return "bg-slate-50 text-slate-700 border-slate-200";
    }
  };

  const copyRef = async (id: string, text: string) => {
    try { await navigator.clipboard.writeText(text); setCopiedId(id); setTimeout(() => setCopiedId(null), 1500); } catch {}
  };
  const toggleExpanded = (id: string) => setExpanded((p) => ({ ...p, [id]: !p[id] }));

  const withinRange = (dateStr: string) => {
    if (dateRange === "ALL") return true;
    const d = new Date(`${dateStr}T00:00:00Z`);
    if (isNaN(d.getTime())) return true;
    const days = dateRange === "7" ? 7 : 30;
    return d.getTime() >= Date.now() - days * 86400000;
  };

  const counts: Record<StatusFilter, number> = {
    ALL: recentActivity.length,
    PASSED: recentActivity.filter(a => normStatus(a.status) === "PASSED").length,
    REVIEW: recentActivity.filter(a => normStatus(a.status) === "REVIEW").length,
    FAILED: recentActivity.filter(a => normStatus(a.status) === "FAILED").length,
  };
  const q = searchQuery.toLowerCase();
  const filteredActivity = recentActivity
    .filter(a =>
      (statusFilter === "ALL" || normStatus(a.status) === statusFilter) &&
      (riskBand === "ALL" || riskBandOf(a.riskScore) === riskBand) &&
      withinRange(a.date) &&
      (q === "" || (a.invoiceNo || "").toLowerCase().includes(q) || (a.buyer || "").toLowerCase().includes(q) || buyerLabel(a.buyer).toLowerCase().includes(q))
    )
    .slice()
    .sort((x, y) =>
      sortKey === "NEW" ? (y.date || "").localeCompare(x.date || "") :
      sortKey === "OLD" ? (x.date || "").localeCompare(y.date || "") :
      sortKey === "RISK_DESC" ? y.riskScore - x.riskScore : x.riskScore - y.riskScore
    );
  const filtersActive = statusFilter !== "ALL" || riskBand !== "ALL" || dateRange !== "ALL" || sortKey !== "NEW" || searchQuery !== "";
  const resetFilters = () => { setStatusFilter("ALL"); setRiskBand("ALL"); setDateRange("ALL"); setSortKey("NEW"); setSearchQuery(""); };

  const IssuesBlock = ({ a }: { a: any }) => {
    const issues: any[] = a.issues || [];
    if (!issues.length) return <span className="text-slate-400 text-xs">Clean run</span>;
    const open = !!expanded[a.id];
    const shown = open ? issues : issues.slice(0, 2);
    return (
      <div className="flex flex-col gap-1 whitespace-normal">
        {shown.map((iss: any, i: number) => (
          <div key={i} className="flex flex-col gap-0.5">
            <span className={"text-[11px] font-bold " + (iss.type === "CRITICAL_FAIL" ? "text-rose-600" : "text-amber-600")}>
              {iss.type === "CRITICAL_FAIL" ? "FAIL" : "WARN"}: {iss.field}
            </span>
            {open && iss.message && <span className="text-[11px] leading-4 text-slate-500">{iss.message}</span>}
          </div>
        ))}
        {issues.length > 2 && (
          <button onClick={() => toggleExpanded(a.id)} aria-expanded={open}
            className="self-start inline-flex items-center gap-1 text-[11px] font-bold text-sky-600 hover:text-sky-700 transition-colors">
            {open ? <><ChevronUp className="w-3 h-3" /> Show less</> : <><ChevronDown className="w-3 h-3" /> +{issues.length - 2} more</>}
          </button>
        )}
      </div>
    );
  };

  const EmptyState = ({ filtered }: { filtered: boolean }) => (
    <div className="flex flex-col items-center justify-center py-12 text-slate-400">
      <FileText className="w-10 h-10 mb-3 opacity-20" />
      <p className="text-sm font-medium">{filtered ? "No scans match your filters." : "No recent scans found."}</p>
      <p className="text-xs mt-1">{filtered ? "Try adjusting or resetting the filters." : "Upload a document to get started."}</p>
      {filtered && (
        <button onClick={resetFilters} className="mt-3 inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-slate-900 text-white text-xs font-bold hover:bg-slate-800 transition-colors">
          <RotateCcw className="w-3.5 h-3.5" /> Reset filters
        </button>
      )}
    </div>
  );

  if (isLoading) {
    return (
      <div className="p-4 sm:p-8 max-w-7xl mx-auto space-y-6 sm:space-y-8 animate-pulse">
        <div className="space-y-2"><div className="h-8 bg-slate-200 rounded-md w-1/4"></div><div className="h-4 bg-slate-200 rounded-md w-1/3"></div></div>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-6">{[1, 2, 3, 4].map((i) => <div key={i} className="h-28 sm:h-32 bg-slate-200 rounded-2xl"></div>)}</div>
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 sm:gap-6"><div className="lg:col-span-2 h-64 sm:h-80 bg-slate-200 rounded-2xl"></div><div className="h-64 sm:h-80 bg-slate-200 rounded-2xl"></div></div>
        <div className="h-64 bg-slate-200 rounded-2xl"></div>
      </div>
    );
  }

  return (
    <div className="p-4 sm:p-8 max-w-7xl mx-auto space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 sm:gap-4">
        <div>
          <h1 className="text-2xl font-extrabold text-slate-900 tracking-tight">Overview</h1>
          <p className="text-sm text-slate-500 mt-1">Welcome back. Here is your real-time activity.</p>
        </div>
        <Link href="/ai-docs">
          <button className="flex items-center justify-center gap-2 px-5 py-2.5 bg-sky-600 hover:bg-sky-700 text-white font-bold text-sm rounded-xl transition-colors shadow-sm cursor-pointer">
            <FileText className="w-4 h-4" /> New Scan
          </button>
        </Link>
      </div>

      {fetchError && (
        <div className="p-4 bg-amber-50 border border-amber-200 rounded-xl flex items-center gap-3 text-amber-700 animate-in fade-in slide-in-from-top-2">
          <AlertTriangle className="w-5 h-5 shrink-0" />
          <p className="text-sm font-semibold">{fetchError}</p>
        </div>
      )}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-6">
        <div className="bg-white p-4 sm:p-6 rounded-2xl border border-slate-200 shadow-sm flex flex-col justify-between">
          <div className="flex justify-between items-start">
            <div><p className="text-xs sm:text-sm font-medium text-slate-500 mb-1">Total Scans</p><h3 className="text-2xl sm:text-3xl font-black text-slate-900 tabular-nums">{stats.totalScans.toLocaleString()}</h3></div>
            <div className="p-2 sm:p-3 bg-sky-50 text-sky-600 rounded-xl"><FileText className="w-4 h-4 sm:w-5 sm:h-5" /></div>
          </div>
        </div>
        <div className="bg-white p-4 sm:p-6 rounded-2xl border border-slate-200 shadow-sm flex flex-col justify-between">
          <div className="flex justify-between items-start">
            <div><p className="text-xs sm:text-sm font-medium text-slate-500 mb-1">Blocked Risks</p><h3 className="text-2xl sm:text-3xl font-black text-slate-900 tabular-nums">{stats.blockedRisks.toLocaleString()}</h3></div>
            <div className="p-2 sm:p-3 bg-rose-50 text-rose-600 rounded-xl"><ShieldAlert className="w-4 h-4 sm:w-5 sm:h-5" /></div>
          </div>
        </div>
        <div className="bg-white p-4 sm:p-6 rounded-2xl border border-slate-200 shadow-sm flex flex-col justify-between">
          <div className="flex justify-between items-start">
            <div><p className="text-xs sm:text-sm font-medium text-slate-500 mb-1">Saved Hours</p><h3 className="text-2xl sm:text-3xl font-black text-slate-900 tabular-nums">{stats.savedHours}h</h3></div>
            <div className="p-2 sm:p-3 bg-amber-50 text-amber-600 rounded-xl"><Clock className="w-4 h-4 sm:w-5 sm:h-5" /></div>
          </div>
        </div>
        <div className="bg-white p-4 sm:p-6 rounded-2xl border border-slate-200 shadow-sm flex flex-col justify-between">
          <div className="flex justify-between items-start">
            <div><p className="text-xs sm:text-sm font-medium text-slate-500 mb-1">Avg Confidence</p><h3 className="text-2xl sm:text-3xl font-black text-slate-900 tabular-nums">{stats.avgConfidence}%</h3></div>
            <div className="p-2 sm:p-3 bg-emerald-50 text-emerald-600 rounded-xl"><Activity className="w-4 h-4 sm:w-5 sm:h-5" /></div>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 sm:gap-6">
        <div className="lg:col-span-2 bg-white p-4 sm:p-6 rounded-2xl border border-slate-200 shadow-sm">
          <h3 className="text-sm font-bold text-slate-700 mb-4 sm:mb-6">Scanning Volume (Last 7 Days)</h3>
          <div className="h-56 sm:h-72 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={chartData} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                <defs><linearGradient id="colorScans" x1="0" y1="0" x2="0" y2="1"><stop offset="5%" stopColor="#0ea5e9" stopOpacity={0.3} /><stop offset="95%" stopColor="#0ea5e9" stopOpacity={0} /></linearGradient></defs>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e2e8f0" />
                <XAxis dataKey="name" axisLine={false} tickLine={false} tick={{ fill: "#64748b", fontSize: 11 }} dy={10} />
                <YAxis axisLine={false} tickLine={false} tick={{ fill: "#64748b", fontSize: 11 }} allowDecimals={false} />
                <Tooltip contentStyle={{ borderRadius: "12px", border: "none", boxShadow: "0 4px 6px -1px rgb(0 0 0 / 0.1)" }} cursor={{ stroke: "#cbd5e1", strokeWidth: 1, strokeDasharray: "3 3" }} />
                <Area type="monotone" dataKey="scans" stroke="#0ea5e9" strokeWidth={3} fillOpacity={1} fill="url(#colorScans)" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="bg-white p-4 sm:p-6 rounded-2xl border border-slate-200 shadow-sm">
          <h3 className="text-sm font-bold text-slate-700 mb-4 sm:mb-6">Status Breakdown</h3>
          <div className="h-56 sm:h-72 w-full flex items-center justify-center">
            {pieData.every((d) => d.value === 0) ? (
              <p className="text-sm text-slate-400 font-medium">No data available</p>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={pieData} cx="50%" cy="45%" innerRadius={55} outerRadius={80} paddingAngle={5} dataKey="value" stroke="none">
                    {pieData.map((entry, index) => (<Cell key={`cell-${index}`} fill={entry.color} />))}
                  </Pie>
                  <Tooltip contentStyle={{ borderRadius: "8px", border: "none", boxShadow: "0 4px 6px -1px rgb(0 0 0 / 0.1)" }} />
                  <Legend verticalAlign="bottom" height={36} iconType="circle" formatter={(value) => <span className="text-slate-600 text-xs sm:text-sm font-medium ml-1">{value}</span>} />
                </PieChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>
      </div>

      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="p-4 sm:p-6 border-b border-slate-200 space-y-3">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <h3 className="text-sm font-bold text-slate-700">Recent Activity <span className="ml-1 text-xs font-semibold text-slate-400">({filteredActivity.length})</span></h3>
            <div className="relative w-full sm:w-72">
              <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none"><Search className="w-4 h-4 text-slate-400" /></div>
              <input type="text" placeholder="Search Invoice or Buyer..." value={searchQuery} onChange={(e) => setSearchQuery(e.target.value)} aria-label="Search recent activity"
                className="w-full pl-10 pr-4 py-2 border border-slate-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-transparent transition-all" />
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 text-xs font-bold text-slate-500"><Filter className="w-3.5 h-3.5" /> Filter:</span>
            {(["ALL", "PASSED", "REVIEW", "FAILED"] as StatusFilter[]).map(f => (
              <button key={f} onClick={() => setStatusFilter(f)}
                className={`px-3 py-1.5 rounded-full text-xs font-bold border transition-colors ${statusFilter === f ? "bg-slate-900 text-white border-slate-900" : "bg-white text-slate-600 border-slate-200 hover:bg-slate-50"}`}>
                {f === "ALL" ? "All" : f === "PASSED" ? "Passed" : f === "REVIEW" ? "Warnings" : "Failed"}
                <span className="ml-1 opacity-70 tabular-nums">{counts[f]}</span>
              </button>
            ))}
          </div>
          <div className="flex flex-col sm:flex-row sm:items-center gap-2">
            <div className="grid grid-cols-3 gap-2 flex-1 sm:flex-none">
              <select value={riskBand} onChange={(e) => setRiskBand(e.target.value as RiskBand)} aria-label="Filter by risk band" className={selCls}>
                <option value="ALL">All risks</option>
                <option value="HIGH">High (&gt;70)</option>
                <option value="MED">Medium (31-70)</option>
                <option value="LOW">Low (0-30)</option>
              </select>
              <select value={dateRange} onChange={(e) => setDateRange(e.target.value as DateRange)} aria-label="Filter by date range" className={selCls}>
                <option value="ALL">All time</option>
                <option value="7">Last 7 days</option>
                <option value="30">Last 30 days</option>
              </select>
              <select value={sortKey} onChange={(e) => setSortKey(e.target.value as SortKey)} aria-label="Sort activity" className={selCls}>
                <option value="NEW">Newest first</option>
                <option value="OLD">Oldest first</option>
                <option value="RISK_DESC">Risk: high to low</option>
                <option value="RISK_ASC">Risk: low to high</option>
              </select>
            </div>
            {filtersActive && (
              <button onClick={resetFilters} className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 text-xs font-bold text-slate-600 hover:bg-slate-50 transition-colors">
                <RotateCcw className="w-3.5 h-3.5" /> Reset
              </button>
            )}
          </div>
        </div>

        {/* Mobile card list */}
        <div className="md:hidden divide-y divide-slate-100">
          {filteredActivity.length === 0 ? <EmptyState filtered={recentActivity.length > 0} /> : filteredActivity.map((a) => (
            <div key={a.id} className="p-4 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <button onClick={() => copyRef(a.id, refLabel(a.invoiceNo))} className="font-mono text-xs font-bold text-slate-800 flex items-center gap-1.5" title="Copy reference">
                  {refLabel(a.invoiceNo)} {copiedId === a.id ? <Check className="w-3 h-3 text-emerald-600" /> : <Copy className="w-3 h-3 text-slate-400" />}
                </button>
                <span className={`inline-flex items-center px-2.5 py-1 rounded-full text-xs font-bold border ${getStatusBadge(a.status)}`}>{a.status}</span>
              </div>
              <div className="flex items-center justify-between text-xs text-slate-500">
                <span>{a.date}</span>
                <span className={`font-mono font-bold ${riskClass(a.riskScore)}`}>Risk {a.riskScore}</span>
              </div>
              <div className="flex items-center gap-1.5 text-xs text-slate-500"><Lock className="w-3 h-3" /> {buyerLabel(a.buyer)}</div>
              <IssuesBlock a={a} />
            </div>
          ))}
        </div>

        {/* Desktop table */}
        <div className={`hidden md:block overflow-x-auto ${scrollCls}`}>
          <table className="w-full text-left text-sm whitespace-nowrap">
            <thead className="bg-slate-50 border-b border-slate-200 text-slate-500">
              <tr>
                <th className="px-6 py-4 font-semibold">Date</th>
                <th className="px-6 py-4 font-semibold">Reference</th>
                <th className="px-6 py-4 font-semibold">Buyer</th>
                <th className="px-6 py-4 font-semibold">Status</th>
                <th className="px-6 py-4 font-semibold">Issues / Warnings</th>
                <th className="px-6 py-4 font-semibold text-right">Risk Score</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filteredActivity.length === 0 ? (
                <tr><td colSpan={6}><EmptyState filtered={recentActivity.length > 0} /></td></tr>
              ) : filteredActivity.map((activity) => (
                <tr key={activity.id} className="hover:bg-slate-50/50 transition-colors align-top">
                  <td className="px-6 py-4 text-slate-600 font-medium">{activity.date}</td>
                  <td className="px-6 py-4">
                    <button onClick={() => copyRef(activity.id, refLabel(activity.invoiceNo))} className="font-mono text-xs font-bold text-slate-800 flex items-center gap-1.5 hover:text-sky-600" title="Copy reference">
                      {refLabel(activity.invoiceNo)} {copiedId === activity.id ? <Check className="w-3 h-3 text-emerald-600" /> : <Copy className="w-3 h-3 text-slate-400" />}
                    </button>
                  </td>
                  <td className="px-6 py-4 text-slate-600"><span className="inline-flex items-center gap-1.5"><Lock className="w-3 h-3 text-slate-400" />{buyerLabel(activity.buyer)}</span></td>
                  <td className="px-6 py-4"><span className={`inline-flex items-center px-2.5 py-1 rounded-full text-xs font-bold border ${getStatusBadge(activity.status)}`}>{activity.status}</span></td>
                  <td className="px-6 py-4 max-w-md"><IssuesBlock a={activity} /></td>
                  <td className="px-6 py-4 text-right"><span className={`font-mono font-bold ${riskClass(activity.riskScore)}`}>{activity.riskScore}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}