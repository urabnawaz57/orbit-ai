"use client";
import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { Mail, Lock, Eye, EyeOff, Loader2, ArrowRight, ShieldCheck } from "lucide-react";
import Logo from "@/components/Logo";

export default function LoginPage() {
  const router = useRouter();
  const [isLogin, setIsLogin] = useState(true);
  const [showPassword, setShowPassword] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [formData, setFormData] = useState({ name: "", email: "", password: "" });
  const handleSubmit = async (e: React.FormEvent) => { e.preventDefault(); setIsLoading(true); await new Promise(r => setTimeout(r, 1000)); router.push("/dashboard"); };
  return (
    <div className="min-h-screen w-full flex">
      <div className="hidden lg:flex w-1/2 bg-slate-900 flex-col justify-between p-12 relative overflow-hidden"><div className="relative z-10"><Logo /></div></div>
      <div className="w-full lg:w-1/2 flex items-center justify-center bg-slate-50 p-6 sm:p-12">
        <div className="w-full max-w-md space-y-8">
          <div className="text-center lg:text-left"><div className="lg:hidden flex justify-center mb-8"><Logo isLight={true} /></div><h2 className="text-3xl font-extrabold text-slate-900">{isLogin ? "Welcome back" : "Create an account"}</h2></div>
          <div className="bg-white p-6 sm:p-8 rounded-2xl shadow-sm border">
            <button onClick={() => router.push("/dashboard")} className="w-full flex items-center justify-center gap-3 py-3 border rounded-xl font-semibold text-sm mb-6">Continue with Google</button>
            <form onSubmit={handleSubmit} className="space-y-4">
              <input type="email" required placeholder="Email" value={formData.email} onChange={e => setFormData({...formData, email: e.target.value})} className="w-full px-4 py-3 border rounded-xl" />
              <input type="password" required placeholder="Password" value={formData.password} onChange={e => setFormData({...formData, password: e.target.value})} className="w-full px-4 py-3 border rounded-xl" />
              <button type="submit" disabled={isLoading} className="w-full py-3 bg-sky-600 text-white font-bold rounded-xl">{isLoading ? <Loader2 className="w-5 h-5 animate-spin mx-auto" /> : "Sign In"}</button>
            </form>
          </div>
          <p className="text-center text-sm">Don't have an account? <button onClick={() => setIsLogin(!isLogin)} className="font-bold text-sky-600">Sign up</button></p>
        </div>
      </div>
    </div>
  );
}
