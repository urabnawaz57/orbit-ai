// File: frontend/components/RecentActivity.tsx
"use client";
import { Search, Filter, Download, Eye } from "lucide-react";

const mockData = [
  { id: "INV-2026-001", name: "Commercial_Invoice.pdf", date: "2026-10-18 10:30 AM", status: "PASSED", type: "Invoice" },
  { id: "INV-2026-002", name: "Packing_List_Final.pdf", date: "2026-10-18 09:15 AM", status: "FAILED", type: "Packing List" },
  { id: "INV-2026-003", name: "BL_Maersk.pdf", date: "2026-10-17 04:45 PM", status: "REVIEW", type: "B/L" },
  { id: "INV-2026-004", name: "Iran_Invoice_03.pdf", date: "2026-10-17 02:20 PM", status: "FAILED", type: "Invoice" },
];

export default function RecentActivity() {
  return (
    <div className="bg-white border border-slate-200 rounded-xl shadow-sm overflow-hidden">
      <div className="p-5 border-b border-slate-200 flex justify-between items-center bg-slate-50/50">
        <h2 className="text-lg font-bold text-slate-900">Recent Activity</h2>
        <div className="flex gap-2">
          <div className="flex items-center bg-white border border-slate-200 rounded-lg px-2 py-1.5">
            <Search className="w-4 h-4 text-slate-400 mr-2" />
            <input type="text" placeholder="Search files..." className="text-sm outline-none w-32" />
          </div>
          <button className="flex items-center gap-2 px-3 py-1.5 border border-slate-200 rounded-lg text-sm text-slate-600 hover:bg-slate-50">
            <Filter className="w-4 h-4" /> Filter
          </button>
        </div>
      </div>
      <table className="w-full text-left text-sm">
        <thead className="bg-slate-50 text-slate-500 font-medium border-b border-slate-200">
          <tr>
            <th className="px-6 py-3">File Name</th>
            <th className="px-6 py-3">Date</th>
            <th className="px-6 py-3">Status</th>
            <th className="px-6 py-3 text-right">Action</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {mockData.map((row) => (
            <tr key={row.id} className="hover:bg-slate-50/50 transition-colors">
              <td className="px-6 py-4">
                <div className="font-semibold text-slate-900">{row.name}</div>
                <div className="text-xs text-slate-500">{row.type}</div>
              </td>
              <td className="px-6 py-4 text-slate-600">{row.date}</td>
              <td className="px-6 py-4">
                <span className={"px-2.5 py-1 rounded-full text-xs font-bold " + (row.status === "PASSED" ? "bg-emerald-100 text-emerald-700" : row.status === "FAILED" ? "bg-rose-100 text-rose-700" : "bg-amber-100 text-amber-700")}>
                  {row.status}
                </span>
              </td>
              <td className="px-6 py-4 text-right">
                <div className="flex items-center justify-end gap-2">
                  <button className="p-1.5 text-slate-400 hover:text-sky-600 rounded"><Eye className="w-4 h-4" /></button>
                  <button className="p-1.5 text-slate-400 hover:text-sky-600 rounded"><Download className="w-4 h-4" /></button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}