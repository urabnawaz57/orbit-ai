// File: frontend/app/register/page.tsx
// Purpose: Beautiful register page (no Google button — email only per directive)
// Version: 2.0.0

"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { api, ApiError } from "@/lib/api";
import { OrbitLogo } from "@/components/ui/icons";
import {
  Card, PrimaryButton, FieldLabel, TextInput,
} from "@/components/ui/primitives";

interface RegisterResponse { ok: boolean; token?: string; user?: unknown; message?: string; }

export default function RegisterPage() {
  const router = useRouter();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [country, setCountry] = useState("");
  const [agreed, setAgreed] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null); setSuccess(null);
    if (!agreed) { setError("You must accept the Terms & Privacy Policy."); return; }
    if (password.length < 8) { setError("Password must be at least 8 characters."); return; }
    setLoading(true);
    try {
      const r = await api.post<RegisterResponse>("/api/auth/register", {
        full_name: fullName, email, password, country,
      });
      if (r.message) setSuccess(r.message);
      else setSuccess("Account created — check your email to verify.");
      setTimeout(() => router.push("/verify-email?email=" + encodeURIComponent(email)), 1400);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Registration failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-slate-50 to-slate-100 px-4 py-10">
      <div className="w-full max-w-md">
        <div className="flex flex-col items-center mb-6">
          <Link href="/" className="flex items-center gap-2 text-brand-600">
            <OrbitLogo size={28} />
            <span className="text-lg font-bold tracking-tight text-slate-900">ORBIT</span>
          </Link>
          <div className="text-xs text-slate-400 font-medium uppercase tracking-wider mt-1">
            Trust Core
          </div>
        </div>

        <Card className="p-6 sm:p-8">
          <h1 className="text-xl font-semibold text-slate-900 tracking-tight text-center">
            Create your account
          </h1>
          <p className="text-sm text-slate-500 text-center mt-1 mb-6">
            Secure B2B trade with escrow-backed SafePay.
          </p>

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <FieldLabel>Full Name</FieldLabel>
              <TextInput value={fullName} onChange={(e) => setFullName(e.target.value)}
                placeholder="Your full name" autoComplete="name" required />
            </div>
            <div>
              <FieldLabel>Email</FieldLabel>
              <TextInput type="email" value={email} onChange={(e) => setEmail(e.target.value)}
                placeholder="you@company.com" autoComplete="email" required />
            </div>
            <div>
              <FieldLabel>Password (min 8 chars)</FieldLabel>
              <TextInput type="password" value={password} onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••" autoComplete="new-password" required />
            </div>
            <div>
              <FieldLabel>Country (ISO 3166-1 alpha-2)</FieldLabel>
              <TextInput value={country} onChange={(e) => setCountry(e.target.value.toUpperCase())}
                maxLength={2} placeholder="e.g., PK" required />
            </div>

            <label className="flex items-start gap-2 text-xs text-slate-600">
              <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)}
                className="mt-0.5" />
              <span>
                I agree to the{" "}
                <Link href="/legal/terms" className="text-brand-600 hover:underline">Terms</Link>
                {" "}and{" "}
                <Link href="/legal/privacy" className="text-brand-600 hover:underline">Privacy Policy</Link>.
              </span>
            </label>

            {error && (
              <div className="text-sm text-red-700 bg-red-50 border border-red-200 rounded-lg px-4 py-2">
                {error}
              </div>
            )}
            {success && (
              <div className="text-sm text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg px-4 py-2">
                {success}
              </div>
            )}

            <PrimaryButton type="submit" loading={loading} className="w-full justify-center">
              {loading ? "Creating account…" : "Create Account"}
            </PrimaryButton>
          </form>

          <div className="mt-6 text-center text-sm text-slate-600">
            Already have an account?{" "}
            <Link href="/login" className="text-brand-600 font-medium hover:underline">
              Sign in
            </Link>
          </div>
        </Card>
      </div>
    </div>
  );
}
