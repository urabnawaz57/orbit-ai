// File: frontend/app/verify-email/page.tsx
// Purpose: Handle email verification link + confirmation message
"use client";

import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";

function VerifyContent() {
  const params = useSearchParams();
  const token = params.get("token");
  const email = params.get("email");
  const [state, setState] = useState<"idle" | "loading" | "success" | "error">(
    token ? "loading" : "idle"
  );
  const [message, setMessage] = useState("");

  useEffect(() => {
    if (!token) return;
    api
      .get<{ ok: boolean; email_verified?: boolean; already_verified?: boolean; detail?: string }>(
        `/api/auth/verify-email?token=${encodeURIComponent(token)}`,
        { auth: false }
      )
      .then((res) => {
        if (res.ok) {
          setState("success");
          setMessage(res.already_verified ? "Email already verified." : "Email verified successfully.");
        } else {
          setState("error");
          setMessage(res.detail || "Verification failed");
        }
      })
      .catch((err) => {
        setState("error");
        setMessage(err instanceof ApiError ? err.detail : "Network error");
      });
  }, [token]);

  if (state === "loading") {
    return <p className="text-gray-500">Verifying…</p>;
  }

  if (state === "success") {
    return (
      <div className="space-y-4">
        <div className="text-4xl">✅</div>
        <h1 className="text-2xl font-bold text-green-700">Email verified</h1>
        <p className="text-gray-600">{message}</p>
        <Link href="/login" className="inline-block rounded-md bg-brand-600 px-5 py-2 text-white hover:bg-brand-700">
          Continue to Login
        </Link>
      </div>
    );
  }

  if (state === "error") {
    return (
      <div className="space-y-4">
        <div className="text-4xl">⚠️</div>
        <h1 className="text-2xl font-bold text-red-700">Verification failed</h1>
        <p className="text-gray-600">{message}</p>
        <Link href="/login" className="inline-block rounded-md border border-gray-300 px-5 py-2 text-gray-700 hover:bg-gray-50">
          Back to Login
        </Link>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="text-4xl">📧</div>
      <h1 className="text-2xl font-bold text-gray-900">Check your email</h1>
      <p className="text-gray-600">
        We sent a verification link
        {email ? <> to <b>{email}</b></> : null}. Click the link to activate your account.
      </p>
      <p className="text-sm text-gray-500">
        Didn&apos;t receive it? Check spam folder, or{" "}
        <Link href="/login" className="text-brand-600 hover:underline">login again</Link> to resend.
      </p>
    </div>
  );
}

export default function VerifyEmailPage() {
  return (
    <div className="mx-auto max-w-md px-4 py-16">
      <Suspense fallback={<p className="text-gray-500">Loading…</p>}>
        <VerifyContent />
      </Suspense>
    </div>
  );
}