"use client";

import React from "react";
import Link from "next/link";
import Image from "next/image";
import { usePathname } from "next/navigation";
import { LayoutDashboard, FileText, ShieldCheck, Settings } from "lucide-react";
import Logo from "./Logo";
import { useUser } from "@/context/UserContext";

interface SidebarProps {
  isOpen: boolean;
  onClose: () => void;
}

const NAV_ITEMS = [
  { name: "Dashboard", href: "/dashboard", icon: LayoutDashboard },
  { name: "AI Docs", href: "/ai-docs", icon: FileText },
  { name: "Compliance Hub", href: "/compliance", icon: ShieldCheck },
  { name: "Settings", href: "/dashboard/settings", icon: Settings },
];

export default function Sidebar({ isOpen, onClose }: SidebarProps) {
  const pathname = usePathname();
  const { user } = useUser(); // Dynamic User Data

  return (
    <aside className={`fixed inset-y-0 left-0 z-50 w-64 bg-slate-900 flex flex-col transition-transform duration-300 ease-in-out md:static md:translate-x-0 ${isOpen ? "translate-x-0" : "-translate-x-full"}`}>
      <div className="h-16 flex items-center px-6 border-b border-slate-800 shrink-0">
        <Link href="/dashboard" onClick={onClose}><Logo /></Link>
      </div>
      <nav className="flex-1 px-4 py-6 space-y-1.5 overflow-y-auto">
        {NAV_ITEMS.map((item) => {
          const isActive = pathname === item.href || pathname.startsWith(`${item.href}/`);
          return (
            <Link key={item.name} href={item.href} onClick={onClose}
              className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-all duration-200 group ${isActive ? "bg-slate-800 text-white shadow-sm border-l-4 border-sky-500" : "text-slate-400 hover:bg-slate-800/50 hover:text-slate-100 border-l-4 border-transparent"}`}>
              <item.icon className={`w-5 h-5 shrink-0 transition-colors ${isActive ? "text-sky-400" : "text-slate-500 group-hover:text-slate-300"}`} />
              {item.name}
            </Link>
          );
        })}
      </nav>
      <div className="p-4 border-t border-slate-800 shrink-0">
        <div className="flex items-center gap-3 p-3 rounded-xl bg-slate-800/50 border border-slate-700/50">
          <div className="w-10 h-10 rounded-full bg-gradient-to-tr from-sky-500 to-indigo-500 flex items-center justify-center text-white font-bold text-sm shrink-0 shadow-inner overflow-hidden">
            {user.avatarUrl ? (
              <Image src={user.avatarUrl} alt={user.name} width={40} height={40} className="w-full h-full object-cover" unoptimized />
            ) : (
              user.name.charAt(0).toUpperCase()
            )}
          </div>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-semibold text-white truncate">{user.name}</p>
            {/* Dynamic Plan: Capitalizes the first letter (e.g., 'free' -> 'Free Plan') */}
            <p className="text-xs text-slate-400 truncate capitalize">{user.plan || "Free"} Plan</p>
          </div>
        </div>
      </div>
    </aside>
  );
}
