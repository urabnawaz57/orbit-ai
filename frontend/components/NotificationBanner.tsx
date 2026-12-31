"use client";

import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, X } from "lucide-react";
import { createBrowserClient } from "@supabase/ssr";
import { useUser } from "@/context/UserContext";

type Notice = { id: string; title: string; body: string; link?: string };
const api = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const supabase = () =>
  createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);

export default function NotificationBanner() {
  const { user } = useUser();
  const [notice, setNotice] = useState<Notice | null>(null);

  const refresh = useCallback(async () => {
    if (!user.id) return;
    try {
      const { data: { session } } = await supabase().auth.getSession();
      if (!session?.access_token) return;
      const headers = { Authorization: `Bearer ${session.access_token}`, "Content-Type": "application/json" };
      const response = await fetch(`${api}/api/engagement/notifications/mine`, { headers });
      if (!response.ok) return;
      const unread = ((await response.json()).notifications || []).find((item: Notice & { read: boolean }) => !item.read);
      if (!unread) return;
      setNotice(unread);
      await fetch(`${api}/api/engagement/notifications/read`, {
        method: "POST", headers, body: JSON.stringify({ ids: [unread.id] }),
      });
    } catch (error) {
      console.error("Could not refresh account notifications.", error);
    }
  }, [user.id]);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 8000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(null), 8000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  if (!notice) return null;
  return (
    <>
    <style jsx global>{`@keyframes ft-banner-in{from{opacity:0;transform:translate(-50%,-16px)}to{opacity:1;transform:translate(-50%,0)}}`}</style>
    <div role="status" className="fixed left-1/2 top-4 z-[10000] flex w-[min(560px,calc(100vw-2rem))] -translate-x-1/2 items-start gap-3 rounded-xl border border-emerald-200 bg-white p-4 text-slate-900 shadow-xl" style={{ animation: "ft-banner-in 280ms ease-out" }}>
      <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-bold">{notice.title}</p>
        <p className="mt-1 text-xs text-slate-600">{notice.body}</p>
        {notice.link && <a href={notice.link} className="mt-2 inline-block text-xs font-bold text-sky-700">View details</a>}
      </div>
      <button type="button" onClick={() => setNotice(null)} aria-label="Dismiss notification"><X className="h-4 w-4 text-slate-500" /></button>
    </div>
    </>
  );
}
