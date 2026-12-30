"use client";

import React, { useState } from "react";
import { usePathname } from "next/navigation";
import Sidebar from "./Sidebar";
import TopBar from "./TopBar";
import SupportWidget from "./SupportWidget";
import NotificationBanner from "./NotificationBanner";

export default function Shell({ children }: { children: React.ReactNode }) {
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);
  const pathname = usePathname();

  // Hide Sidebar and TopBar on Auth pages AND Landing page
  const isAuthPage = pathname === "/login" || pathname === "/register" || pathname === "/";
  
  if (isAuthPage) {
    return <>{children}</>;
  }

  return (
    <div className="flex h-screen w-full bg-slate-50 overflow-hidden relative">
      {isSidebarOpen && (
        <div className="fixed inset-0 z-40 bg-slate-900/60 backdrop-blur-sm md:hidden transition-opacity" onClick={() => setIsSidebarOpen(false)} />
      )}
      <Sidebar isOpen={isSidebarOpen} onClose={() => setIsSidebarOpen(false)} />
      <div className="flex flex-col flex-1 min-w-0 h-screen overflow-hidden">
        <TopBar onMenuClick={() => setIsSidebarOpen(true)} />
        <main className="flex-1 overflow-y-auto focus:outline-none relative">
          <div className="p-4 sm:p-6 lg:p-8 max-w-7xl mx-auto">{children}</div>
        </main>
      </div>
      
      {!pathname?.startsWith("/admin") && <SupportWidget />}
      {!pathname?.startsWith("/admin") && <NotificationBanner />}
    </div>
  );
}
