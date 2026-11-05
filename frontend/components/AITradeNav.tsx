// File: frontend/components/AITradeNav.tsx
// Purpose: Internal navigation for AI Trade section (does NOT touch SafePay Navbar)
// Version: 1.0.0

"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/ai-trade", label: "Overview" },
  { href: "/ai-trade/upload", label: "Upload" },
  { href: "/ai-trade/analyze", label: "Analyze" },
  { href: "/ai-trade/compliance", label: "Compliance" },
];

export default function AITradeNav() {
  const pathname = usePathname();
  return (
    <nav className="flex gap-4 border-b pb-2 mb-6">
      {LINKS.map((l) => {
        const active =
          pathname === l.href ||
          (l.href !== "/ai-trade" && pathname?.startsWith(l.href));
        return (
          <Link
            key={l.href}
            href={l.href}
            className={
              "text-sm " +
              (active
                ? "font-bold text-blue-700"
                : "text-gray-600 hover:text-black")
            }
          >
            {l.label}
          </Link>
        );
      })}
    </nav>
  );
}
