"use client";
import React, { useState, useRef, useEffect } from "react";
import Image from "next/image";
import Link from "next/link";
import { Menu, Bell, User as UserIcon, Settings, LogOut } from "lucide-react";
import { useUser } from "@/context/UserContext";

export default function TopBar({ onMenuClick }: { onMenuClick: () => void }) {
  const { user } = useUser();
  const [isProfileOpen, setIsProfileOpen] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) setIsProfileOpen(false);
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  return (
    <header className="sticky top-0 z-30 h-16 bg-white border-b border-slate-200 flex items-center justify-between px-4 sm:px-6 shrink-0 shadow-sm">
      <div className="flex items-center gap-4">
        <button onClick={onMenuClick} className="md:hidden p-2 text-slate-500 hover:bg-slate-100 rounded-lg"><Menu className="w-6 h-6" /></button>
        <span className="hidden md:inline-block text-sm font-medium text-slate-500">Enterprise Trade Compliance</span>
      </div>
      <div className="flex items-center gap-3 sm:gap-5">
        <button className="relative p-2 text-slate-500 hover:bg-slate-100 rounded-full"><Bell className="w-5 h-5" /><span className="absolute top-1.5 right-2 w-2 h-2 bg-rose-500 rounded-full border-2 border-white"></span></button>
        <div className="h-6 w-px bg-slate-200 hidden sm:block"></div>
        <div className="relative" ref={dropdownRef}>
          <button onClick={() => setIsProfileOpen(!isProfileOpen)} className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-full bg-gradient-to-tr from-sky-500 to-indigo-500 flex items-center justify-center text-white font-bold overflow-hidden">{user.avatarUrl ? <Image src={user.avatarUrl} alt="U" width={32} height={32} className="rounded-full" unoptimized /> : user.name.charAt(0)}</div>
          </button>
          {isProfileOpen && (
            <div className="absolute right-0 mt-2 w-56 bg-white rounded-xl shadow-lg border py-1 z-50">
              <div className="px-4 py-3 border-b mb-1"><p className="text-sm font-semibold truncate">{user.name}</p><p className="text-xs text-slate-500 truncate">{user.email}</p></div>
              <Link href="/profile" onClick={() => setIsProfileOpen(false)} className="w-full flex items-center gap-2 px-4 py-2 text-sm hover:bg-slate-50"><UserIcon className="w-4 h-4" /> Profile</Link>
              <Link href="/dashboard/settings" onClick={() => setIsProfileOpen(false)} className="w-full flex items-center gap-2 px-4 py-2 text-sm hover:bg-slate-50"><Settings className="w-4 h-4" /> Settings</Link>
              <button className="w-full flex items-center gap-2 px-4 py-2 text-sm text-rose-600 hover:bg-rose-50 border-t mt-1"><LogOut className="w-4 h-4" /> Logout</button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
