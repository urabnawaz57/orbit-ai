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
  const [supabase, setSupabase] = useState<any>(null);

  // Initialize Supabase and listen to Auth Changes
  useEffect(() => {
    if (process.env.NEXT_PUBLIC_SUPABASE_URL && process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY) {
      const client = createBrowserClient(
        process.env.NEXT_PUBLIC_SUPABASE_URL,
        process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
      );
      setSupabase(client);

      // 1. Get current session on load
      client.auth.getSession().then(({ data: { session } }) => {
        if (session?.user) {
          syncUserFromSupabase(session.user);
        }
      });

      // 2. Listen for real-time login/logout
      const { data: authListener } = client.auth.onAuthStateChange((event, session) => {
        if (session?.user) {
          syncUserFromSupabase(session.user);
        } else {
          // If logged out, reset to guest
          setUser(defaultUser); 
        }
      });

      return () => {
        authListener.subscription.unsubscribe();
      };
    }
  }, []);

  const syncUserFromSupabase = (sbUser: any) => {
    // Extract real data from Supabase auth
    const name = sbUser.user_metadata?.full_name || sbUser.email?.split("@")[0] || "User";
    const email = sbUser.email || "";
    
    setUser((prev) => ({
      ...prev,
      name: name,
      email: email,
      // In real app, you would fetch the user's plan from a `users` table in Supabase
      plan: prev.plan, 
    }));
  };

  const updateUser = (data: Partial<User>) => {
    setUser((prev) => {
      const updated = { ...prev, ...data };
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
