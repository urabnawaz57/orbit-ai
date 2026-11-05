"use client";
import React from "react";
import Link from "next/link";
import { LayoutDashboard, FileText, ShieldCheck, Settings } from "lucide-react";
import Logo from "./Logo";

export default function Sidebar({ isOpen, onClose }: { isOpen: boolean, onClose: () => void }) {
  return (
    <aside className={`fixed inset-y-0 left-0 z-50 w-64 bg-slate-900 flex flex-col md:static md:translate-x-0 ${isOpen ? "translate-x-0" : "-translate-x-full"}`}>
      <div className="h-16 flex items-center px-6 border-b border-slate-800">
        <Link href="/dashboard" onClick={onClose}><Logo /></Link>
      </div>
      <nav className="flex-1 px-4 py-6 space-y-1.5">
        <Link href="/dashboard" className="flex items-center gap-3 px-3 py-2.5 text-slate-400 hover:bg-slate-800/50 rounded-lg"><LayoutDashboard size={20}/> Dashboard</Link>
        <Link href="/ai-docs" className="flex items-center gap-3 px-3 py-2.5 text-white bg-slate-800 border-l-4 border-sky-500 rounded-lg"><FileText size={20}/> AI Docs</Link>
        <Link href="/compliance" className="flex items-center gap-3 px-3 py-2.5 text-slate-400 hover:bg-slate-800/50 rounded-lg"><ShieldCheck size={20}/> Compliance</Link>
        <Link href="/dashboard/settings" className="flex items-center gap-3 px-3 py-2.5 text-slate-400 hover:bg-slate-800/50 rounded-lg"><Settings size={20}/> Settings</Link>
      </nav>
      <div className="p-4 border-t border-slate-800">
        <div className="flex items-center gap-3 p-3 rounded-xl bg-slate-800/50">
          <div className="w-10 h-10 rounded-full bg-sky-500 flex items-center justify-center text-white font-bold">G</div>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-semibold text-white">Guest User</p>
            <p className="text-xs text-slate-400">Local Test</p>
          </div>
        </div>
      </div>
    </aside>
  );
}
