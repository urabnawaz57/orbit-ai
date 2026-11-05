// File: frontend/components/Navbar.tsx
// Purpose: Top navigation
"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { clearAuth, getToken, isAdmin } from "@/lib/auth";

const PUBLIC_PATHS = ["/login", "/register", "/verify-email"];

export default function Navbar() {
  const pathname = usePathname();
  const router = useRouter();
  const [authed, setAuthed] = useState(false);
  const [admin, setAdmin] = useState(false);

  useEffect(() => {
    setAuthed(!!getToken());
    setAdmin(isAdmin());
  }, [pathname]);

  if (PUBLIC_PATHS.some((p) => pathname?.startsWith(p))) return null;

  function handleLogout() {
    clearAuth();
    router.push("/login");
  }

  return (
    <nav className="border-b border-gray-200 bg-white">
      <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3">
        <Link href="/" className="flex items-center gap-2">
          <span className="text-xl font-bold text-brand-600">ORBIT</span>
          <span className="text-xs text-gray-500">Trust Core</span>
        </Link>

        {authed && (
          <div className="flex items-center gap-4 text-sm">
            <Link href="/dashboard" className="text-gray-700 hover:text-brand-600">
              Dashboard
            </Link>
            <Link href="/transactions/new" className="text-gray-700 hover:text-brand-600">
              New
            </Link>
            <Link href="/transactions" className="text-gray-700 hover:text-brand-600">
              Transactions
            </Link>
            <Link href="/invitations" className="text-gray-700 hover:text-brand-600">
              Invitations
            </Link>
            {admin && (
              <Link
                href="/admin"
                className="rounded bg-red-100 px-2 py-0.5 text-xs font-medium text-red-700 hover:bg-red-200"
              >
                Admin
              </Link>
            )}
            <Link href="/profile" className="text-gray-700 hover:text-brand-600">
              Profile
            </Link>
            <button
              onClick={handleLogout}
              className="text-gray-500 hover:text-red-600"
            >
              Logout
            </button>
          </div>
        )}

        {!authed && (
          <div className="flex items-center gap-3 text-sm">
            <Link href="/login" className="text-gray-700 hover:text-brand-600">
              Login
            </Link>
            <Link
              href="/register"
              className="rounded-md bg-brand-600 px-3 py-1.5 text-white hover:bg-brand-700"
            >
              Register
            </Link>
          </div>
        )}
      </div>
    </nav>
  );
}