"use client";

import { useEffect, useState } from "react";
import { createBrowserClient } from "@supabase/ssr";
import { MailCheck, Loader2 } from "lucide-react";

export default function VerifyEmailPage() {
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const queryEmail = new URLSearchParams(window.location.search).get("email");
    if (queryEmail) setEmail(queryEmail);
  }, []);

  const resend = async () => {
    if (!email.trim()) {
      setMessage("Enter the email address you used to create your account.");
      return;
    }
    setBusy(true);
    setMessage("");
    try {
      const client = createBrowserClient(
        process.env.NEXT_PUBLIC_SUPABASE_URL!,
        process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!,
      );
      const { error } = await client.auth.resend({
        type: "signup",
        email: email.trim(),
        options: { emailRedirectTo: `${window.location.origin}/auth/callback?next=/dashboard` },
      });
      if (error) throw error;
      setMessage("Verification email sent. Open its link to activate your account.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not resend the verification email.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="min-h-screen grid place-items-center bg-slate-950 p-5">
      <section className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-900 p-7 text-center text-white shadow-2xl">
        <MailCheck className="mx-auto mb-4 h-12 w-12 text-sky-400" />
        <h1 className="text-2xl font-extrabold">Verify your email</h1>
        <p className="mt-3 text-sm leading-6 text-slate-300">
          Confirm your email address to unlock your FalcTrust workspace and 15 free trial credits.
        </p>
        <label className="mt-6 block text-left text-xs font-bold text-slate-300" htmlFor="verify-email">Email address</label>
        <input id="verify-email" type="email" value={email} onChange={(event) => setEmail(event.target.value)}
          className="mt-2 w-full rounded-lg border border-slate-600 bg-slate-950 px-3 py-3 text-sm text-white outline-none focus:border-sky-400" />
        <button onClick={resend} disabled={busy} className="mt-4 flex w-full items-center justify-center gap-2 rounded-lg bg-sky-500 px-4 py-3 text-sm font-bold text-slate-950 disabled:opacity-60">
          {busy && <Loader2 className="h-4 w-4 animate-spin" />} Resend verification email
        </button>
        {message && <p role="status" className="mt-4 break-words text-sm text-sky-200">{message}</p>}
      </section>
    </main>
  );
}
