"use client";
import React, { useState, useEffect } from "react";
import { FileText, ShieldAlert, Clock, Activity, Search, AlertTriangle } from "lucide-react";
import { AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, PieChart, Pie, Cell, Legend } from "recharts";
import Link from "next/link";

export default function DashboardPage() {
  const [isLoading, setIsLoading] = useState(true);
  useEffect(() => { setTimeout(() => setIsLoading(false), 500); }, []);
  if (isLoading) return <div className="p-8">Loading...</div>;
  return (
    <div className="p-6 sm:p-8 max-w-7xl mx-auto space-y-8 animate-in fade-in">
      <div className="flex justify-between items-center"><h1 className="text-2xl font-extrabold">Overview</h1><Link href="/ai-docs"><button className="px-5 py-2.5 bg-sky-600 text-white font-bold rounded-xl flex gap-2"><FileText className="w-4 h-4" /> New Scan</button></Link></div>
      <div className="grid grid-cols-1 md:grid-cols-4 gap-6">
        {["Total Scans", "Blocked Risks", "Saved Hours", "Avg Confidence"].map((title, i) => (
          <div key={i} className="bg-white p-6 rounded-2xl border flex justify-between"><div><p className="text-sm text-slate-500">{title}</p><h3 className="text-3xl font-black mt-1">0</h3></div>{[<FileText/>, <ShieldAlert/>, <Clock/>, <Activity/>][i]}</div>
        ))}
      </div>
      <div className="bg-white p-6 rounded-2xl border"><h3 className="text-sm font-bold mb-6">Scanning Volume</h3><div className="h-72 w-full"><ResponsiveContainer width="100%" height="100%"><AreaChart data={[{name: 'Mon', scans: 0}, {name: 'Tue', scans: 0}]}><XAxis dataKey="name" /><YAxis /><Tooltip /><Area type="monotone" dataKey="scans" stroke="#0ea5e9" fill="#0ea5e9" fillOpacity={0.3} /></AreaChart></ResponsiveContainer></div></div>
    </div>
  );
}
