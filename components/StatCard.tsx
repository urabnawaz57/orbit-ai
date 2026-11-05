// File: frontend/components/StatCard.tsx
"use client";
import { LucideIcon } from "lucide-react";
import { LineChart, Line, ResponsiveContainer } from "recharts";

export default function StatCard({ title, value, icon: Icon, trend, data }: { title: string, value: string, icon: LucideIcon, trend: string, data: any[] }) {
  return (
    <div className="bg-white p-6 rounded-xl border border-slate-200 shadow-sm flex flex-col justify-between">
      <div className="flex justify-between items-start mb-4">
        <div>
          <p className="text-sm font-medium text-slate-500 mb-1">{title}</p>
          <h3 className="text-2xl font-bold text-slate-900">{value}</h3>
        </div>
        <div className="p-2 bg-slate-50 rounded-lg border border-slate-100">
          <Icon className="w-5 h-5 text-slate-600" />
        </div>
      </div>
      <div className="flex items-center justify-between">
        <span className="text-xs font-semibold text-emerald-600 bg-emerald-50 px-2 py-1 rounded">{trend}</span>
        <div className="w-24 h-10">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data}>
              <Line type="monotone" dataKey="val" stroke="#0ea5e9" strokeWidth={2} dot={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
}