"use client";
import React from "react";
import Link from "next/link";
import Image from "next/image";
import { usePathname } from "next/navigation";
import { LayoutDashboard, FileText, ShieldCheck, Settings } from "lucide-react";
import Logo from "./Logo";
import { useUser } from "@/context/UserContext";

export default function Sidebar({ isOpen, onClose }: { isOpen: boolean, onClose: () => void }) {
  const pathname = usePathname();
  const { user } = useUser();
  const NAV = [
    { name: "Dashboard", href: "/dashboard", icon: LayoutDashboard },
    { name: "AI Docs", href: "/ai-docs", icon: FileText },
    { name: "Compliance", href: "/compliance", icon: ShieldCheck },
    { name: "Settings", href: "/dashboard/settings", icon: Settings },
  ];
  return (
    <aside className={`fixed inset-y-0 left-0 z-50 w-64 bg-slate-900 flex flex-col transition-transform duration-300 md:static md:translate-x-0 ${isOpen ? "translate-x-0" : "-translate-x-full"}`}>
      <div className="h-16 flex items-center px-6 border-b border-slate-800"><Link href="/dashboard" onClick={onClose}><Logo /></Link></div>
      <nav className="flex-1 px-4 py-6 space-y-1.5">
        {NAV.map((item) => {
          const isActive = pathname === item.href || pathname.startsWith(`${item.href}/`);
          return (
            <Link key={item.name} href={item.href} onClick={onClose} className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-all ${isActive ? "bg-slate-800 text-white border-l-4 border-sky-500" : "text-slate-400 hover:bg-slate-800/50 border-l-4 border-transparent"}`}>
              <item.icon className={`w-5 h-5 ${isActive ? "text-sky-400" : "text-slate-500"}`} /> {item.name}
            </Link>
          );
        })}
      </nav>
      <div className="p-4 border-t border-slate-800">
        <div className="flex items-center gap-3 p-3 rounded-xl bg-slate-800/50">
          <div className="w-10 h-10 rounded-full bg-gradient-to-tr from-sky-500 to-indigo-500 flex items-center justify-center text-white font-bold">{user.avatarUrl ? <Image src={user.avatarUrl} alt="U" width={40} height={40} className="rounded-full" unoptimized /> : user.name.charAt(0)}</div>
          <div><p className="text-sm font-semibold text-white truncate">{user.name}</p><p className="text-xs text-slate-400 capitalize">{user.plan} Plan</p></div>
        </div>
      </div>
    </aside>
  );
}
