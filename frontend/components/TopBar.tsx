"use client";
import React, { useState, useRef, useEffect, useCallback } from "react";
import Image from "next/image";
import Link from "next/link";
import { Menu, Bell, User as UserIcon, Settings, LogOut } from "lucide-react";
import { useUser } from "@/context/UserContext";

interface Notif { id: string; kind: string; title: string; body: string; link: string; read: boolean; created_at: string; }
const rel = (iso: string) => {
  const s = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "abhi";
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  return `${Math.floor(s / 86400)}d`;
};

export default function TopBar({ onMenuClick }: { onMenuClick: () => void }) {
  const { user } = useUser();
  const [isProfileOpen, setIsProfileOpen] = useState(false);
  const [isNotifOpen, setIsNotifOpen] = useState(false);
  const [notifs, setNotifs] = useState<Notif[]>([]);
  const [unread, setUnread] = useState(0);
  const dropdownRef = useRef<HTMLDivElement>(null);
  const notifRef = useRef<HTMLDivElement>(null);

  const loadNotifs = useCallback(async (markRead = false) => {
    try {
      const { createBrowserClient } = await import("@supabase/ssr");
      const sbx = createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
      const { data: { session } } = await sbx.auth.getSession();
      if (!session?.access_token) return;
      const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      const r = await fetch(`${base}/api/engagement/notifications/mine`, { headers: { Authorization: `Bearer ${session.access_token}` } });
      if (!r.ok) return;
      const list = ((await r.json()).notifications || []) as Notif[];
      setNotifs(list);
      setUnread(list.filter(n => !n.read).length);
      if (markRead && list.some(n => !n.read)) {
        await fetch(`${base}/api/engagement/notifications/read`, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${session.access_token}` }, body: JSON.stringify({}) });
        setUnread(0);
        setNotifs(list.map(n => ({ ...n, read: true })));
      }
    } catch {}
  }, []);

  useEffect(() => {
    loadNotifs(false);
    const t = setInterval(() => loadNotifs(false), 60000);
    return () => clearInterval(t);
  }, [loadNotifs]);

  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) setIsProfileOpen(false);
      if (notifRef.current && !notifRef.current.contains(event.target as Node)) setIsNotifOpen(false);
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  return (
    <header className="sticky top-0 z-30 h-16 bg-white border-b border-slate-200 flex items-center justify-between px-4 sm:px-6 shrink-0 shadow-sm">
      <div className="flex items-center gap-4">
        <button onClick={onMenuClick} className="md:hidden p-2 text-slate-500 hover:bg-slate-100 rounded-lg"> <Menu className="w-6 h-6" /> </button>
        <span className="hidden md:inline-block text-sm font-medium text-slate-500">Enterprise Trade Compliance</span>
      </div>
      <div className="flex items-center gap-3 sm:gap-5">
        <div className="relative" ref={notifRef}>
          <button onClick={() => { const next = !isNotifOpen; setIsNotifOpen(next); if (next) loadNotifs(true); }} aria-label="Notifications"
            className="relative p-2 text-slate-500 hover:bg-slate-100 rounded-full">
            <Bell className="w-5 h-5" />
            {unread > 0 && (
              <span className="absolute top-1 right-1 min-w-[16px] h-4 px-1 bg-rose-500 rounded-full border-2 border-white text-[9px] font-bold text-white flex items-center justify-center">
                {unread > 9 ? "9+" : unread}
              </span>
            )}
          </button>
          {isNotifOpen && (
            <div className="absolute right-0 mt-2 w-80 max-w-[90vw] bg-white rounded-xl shadow-lg border border-slate-200 py-1 z-50 max-h-96 overflow-y-auto">
              {notifs.length === 0 ? (
                <p className="px-4 py-6 text-center text-sm text-slate-400">No notifications yet</p>
              ) : notifs.map(n => (
                <Link key={n.id} href={n.link} onClick={() => setIsNotifOpen(false)}
                  className={`flex flex-col gap-0.5 px-4 py-3 hover:bg-slate-50 border-b border-slate-100 last:border-0 ${n.read ? "" : "bg-sky-50/60"}`}>
                  <span className="text-sm font-bold text-slate-800 flex items-center justify-between gap-2">
                    {n.title}<span className="text-[10px] font-semibold text-slate-400 shrink-0">{rel(n.created_at)}</span>
                  </span>
                  <span className="text-xs text-slate-500">{n.body}</span>
                </Link>
              ))}
            </div>
          )}
        </div>
        <div className="h-6 w-px bg-slate-200 hidden sm:block" />
        <div className="relative" ref={dropdownRef}>
          <button onClick={() => setIsProfileOpen(!isProfileOpen)} className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-full bg-gradient-to-tr from-sky-500 to-indigo-500 flex items-center justify-center text-white font-bold overflow-hidden">
              {user.avatarUrl ? <Image src={user.avatarUrl} alt="U" width={32} height={32} className="rounded-full" unoptimized /> : user.name.charAt(0)}
            </div>
          </button>
          {isProfileOpen && (
            <div className="absolute right-0 mt-2 w-56 bg-white rounded-xl shadow-lg border py-1 z-50">
              <div className="px-4 py-3 border-b mb-1"> <p className="text-sm font-semibold truncate">{user.name}</p> <p className="text-xs text-slate-500 truncate">{user.email}</p> </div>
              <Link href="/profile" onClick={() => setIsProfileOpen(false)} className="w-full flex items-center gap-2 px-4 py-2 text-sm hover:bg-slate-50"> <UserIcon className="w-4 h-4" /> Profile</Link>
              <Link href="/dashboard/settings" onClick={() => setIsProfileOpen(false)} className="w-full flex items-center gap-2 px-4 py-2 text-sm hover:bg-slate-50"> <Settings className="w-4 h-4" /> Settings</Link>
              <button className="w-full flex items-center gap-2 px-4 py-2 text-sm text-rose-600 hover:bg-rose-50 border-t mt-1"> <LogOut className="w-4 h-4" /> Logout</button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}