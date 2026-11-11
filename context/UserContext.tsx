"use client";

import React, { createContext, useContext, useState, useEffect, ReactNode } from "react";

export interface User {
  name: string;
  email: string;
  role: string;
  plan: string; // Added Plan dynamically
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

  // Load from LocalStorage on Mount (Simulating DB Fetch)
  useEffect(() => {
    const savedUser = localStorage.getItem("orbit_user_data");
    if (savedUser) {
      try { setUser(JSON.parse(savedUser)); } catch (e) {}
    }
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
