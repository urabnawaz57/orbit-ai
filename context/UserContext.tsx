"use client";
import React, { createContext, useContext, useState, useEffect, ReactNode } from "react";
import { createBrowserClient } from "@supabase/ssr";

export interface User {
  name: string;
  email: string;
  role: string;
  plan: string;
  avatarUrl?: string;
}
interface UserContextType {
  user: User;
  updateUser: (data: Partial<User>) => void;
}
const defaultUser: User = {
  name: "Guest User",
  email: "guest@orbitai.com",
  role: "Admin",
  plan: "free",
};
const UserContext = createContext<UserContextType | undefined>(undefined);

export function UserProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User>(defaultUser);

  useEffect(() => {
    const savedUser = localStorage.getItem("orbit_user_data");
    if (savedUser) {
      try { setUser(JSON.parse(savedUser)); } catch (e) {}
    }
    // [FIX] plan/email ab SERVER se align hote hain - localStorage sirf cache hai
    (async () => {
      try {
        const supabase = createBrowserClient(
          process.env.NEXT_PUBLIC_SUPABASE_URL!,
          process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!
        );
        const { data: { session } } = await supabase.auth.getSession();
        if (!session?.access_token) return;
        const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
        const res = await fetch(`${backendUrl}/api/usage/me`, {
          headers: { Authorization: `Bearer ${session.access_token}` },
        });
        if (!res.ok) return;
        const u = await res.json();
        setUser((prev) => {
          const updated: User = {
            ...prev,
            email: session.user.email || prev.email,
            name: prev.name !== "Guest User" ? prev.name : (session.user.user_metadata?.full_name || session.user.email?.split("@")[0] || prev.name),
            plan: u.plan || prev.plan,
          };
          localStorage.setItem("orbit_user_data", JSON.stringify(updated));
          return updated;
        });
      } catch {}
    })();
  }, []);

  const updateUser = (data: Partial<User>) => {
    setUser((prev) => {
      const updated = { ...prev, ...data };
      localStorage.setItem("orbit_user_data", JSON.stringify(updated));
      return updated;
    });
  };

  return (
    <UserContext.Provider value={{ user, updateUser }}>
      {children}
    </UserContext.Provider>
  );
}

export function useUser() {
  const context = useContext(UserContext);
  if (!context) throw new Error("useUser must be used within UserProvider");
  return context;
}