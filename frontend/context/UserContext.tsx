"use client";
import React, { createContext, useContext, useState, useEffect, useCallback, ReactNode } from "react";
import { createBrowserClient } from "@supabase/ssr";
export interface User { id?: string; name: string; email: string; role: string; plan: string; company?: string; phone?: string; avatarUrl?: string; }
interface Ctx { user: User; loading: boolean; updateUser: (d: Partial<User>) => void; saveProfile: (d: { name?: string; company?: string; phone?: string }) => Promise<void>; uploadAvatar: (f: File) => Promise<void>; refresh: () => Promise<void>; }
const guest: User = { name: "Account", email: "", role: "User", plan: "free_trial" };
const sb = () => createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
const C = createContext<Ctx | undefined>(undefined);
export function UserProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User>(() => {
    if (typeof window === "undefined") return guest;
    try { const c = localStorage.getItem("orbit_user_data"); if (c) return { ...guest, ...JSON.parse(c) }; } catch {}
    return guest;
  });
  const [loading, setLoading] = useState(true);
  const hydrate = useCallback(async () => {
    try {
      const client = sb();
      const { data: { session } } = await client.auth.getSession();
      if (!session?.user) {
        setUser(guest);
        localStorage.removeItem("orbit_user_data");
        setLoading(false);
        return;
      }
      if (!session.user.email_confirmed_at) {
        setUser(guest);
        localStorage.removeItem("orbit_user_data");
        setLoading(false);
        return;
      }
      const uid = session.user.id; const email = session.user.email || "";
      const meta: any = session.user.user_metadata || {};
      const fallbackName = meta.full_name || meta.name || email.split("@")[0] || "Account";
      let row: any = null;
      try {
        const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
        const synced = await fetch(`${backendUrl}/api/auth/sync`, {
          method: "POST",
          headers: { Authorization: `Bearer ${session.access_token}` },
        });
        if (synced.ok) row = await synced.json();
      } catch {}
      const core = await client.from("users").select("full_name,company_name,phone,plan,role").eq("id", uid).maybeSingle();
      row = core.data || row;
      if (!row && !core.error) {
        const ins = await client.from("users").insert({
          id: uid, email, full_name: fallbackName,
          company_name: meta.company_name || "", plan: "free_trial",
          scans_used: 0, scans_limit: 15,
        }).select("full_name,company_name,phone,plan,role").maybeSingle();
        row = ins.data;
      }
      let avatar = meta.avatar_url || "";
      try { const av = await client.from("users").select("avatar_url").eq("id", uid).maybeSingle(); if (av.data?.avatar_url) avatar = av.data.avatar_url; } catch {}
      const next: User = {
        id: uid, email,
        name: row?.full_name || fallbackName,
        role: row?.role || "User", plan: row?.plan || "free",
        company: row?.company_name || "", phone: row?.phone || "", avatarUrl: avatar,
      };
      setUser(next); localStorage.setItem("orbit_user_data", JSON.stringify(next));
    } catch {}
    setLoading(false);
  }, []);
  useEffect(() => { hydrate(); }, [hydrate]);
  useEffect(() => {
    const { data: sub } = sb().auth.onAuthStateChange((_e, s) => {
      if (s) hydrate(); else { setUser(guest); localStorage.removeItem("orbit_user_data"); }
    });
    return () => sub.subscription.unsubscribe();
  }, [hydrate]);
  const updateUser = (d: Partial<User>) => setUser(p => { const u = { ...p, ...d }; localStorage.setItem("orbit_user_data", JSON.stringify(u)); return u; });
  const saveProfile = async (d: { name?: string; company?: string; phone?: string }) => {
    const client = sb(); const { data: { session } } = await client.auth.getSession();
    if (!session?.user) throw new Error("Login required to save profile.");
    const payload: any = {};
    if (d.name !== undefined) payload.full_name = d.name;
    if (d.company !== undefined) payload.company_name = d.company;
    if (d.phone !== undefined) payload.phone = d.phone;
    const { error } = await client.from("users").update(payload).eq("id", session.user.id);
    if (error) throw new Error(error.message);
    if (d.name !== undefined) await client.auth.updateUser({ data: { full_name: d.name } });
    setUser(p => { const u = { ...p, name: d.name ?? p.name, company: d.company ?? p.company, phone: d.phone ?? p.phone }; localStorage.setItem("orbit_user_data", JSON.stringify(u)); return u; });
  };
  const uploadAvatar = async (file: File) => {
    if (file.size > 2 * 1024 * 1024) throw new Error("Image must be under 2MB.");
    const dataUrl: string = await new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(String(r.result)); r.onerror = rej; r.readAsDataURL(file); });
    const client = sb(); const { data: { session } } = await client.auth.getSession();
    if (!session?.user) throw new Error("Login required to upload avatar.");
    const { error } = await client.from("users").update({ avatar_url: dataUrl }).eq("id", session.user.id);
    if (error) throw new Error(error.message);
    setUser(p => { const u = { ...p, avatarUrl: dataUrl }; localStorage.setItem("orbit_user_data", JSON.stringify(u)); return u; });
  };
  return <C.Provider value={{ user, loading, updateUser, saveProfile, uploadAvatar, refresh: hydrate }}>{children}</C.Provider>;
}
export function useUser() { const c = useContext(C); if (!c) throw new Error("useUser must be used within UserProvider"); return c; }
