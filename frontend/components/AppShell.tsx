// File: frontend/components/AppShell.tsx
// Purpose: Root shell — Sidebar + top bar (mobile) + main content
// Version: 1.0.0

"use client";

import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import Sidebar from "@/components/Sidebar";
import { MenuIcon } from "@/components/ui/icons";

const PUBLIC_PATHS = ["/login", "/register", "/verify-email", "/legal"];

interface Props { children: ReactNode; }

export default function AppShell({ children }: Props) {
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);

  useEffect(() => {
    setMobileOpen(false);
  }, [pathname]);

  const isPublic = !!pathname && PUBLIC_PATHS.some((p) => pathname.startsWith(p));
  const isLanding = pathname === "/";

  if (isPublic || isLanding) {
    return <>{children}</>;
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <Sidebar mobileOpen={mobileOpen} onClose={() => setMobileOpen(false)} />

      {/* Mobile top bar */}
      <header className="lg:hidden sticky top-0 z-30 h-14 bg-white border-b border-slate-200 flex items-center px-4">
        <button
          type="button"
          onClick={() => setMobileOpen(true)}
          className="p-2 rounded-md text-slate-600 hover:bg-slate-100"
          aria-label="Open menu"
        >
          <MenuIcon size={20} />
        </button>
        <div className="ml-3 text-sm font-bold text-slate-900">ORBIT</div>
      </header>

      {/* Main content */}
      <main className="lg:pl-64 min-h-screen">
        {children}
      </main>
    </div>
  );
}
