"use client";

import { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import { createBrowserClient } from "@supabase/ssr";
import { Mail, Lock, Eye, EyeOff, ArrowRight, ShieldCheck, User, AlertCircle, MailCheck, RefreshCw } from "lucide-react";
import Link from "next/link";
import OrbitSpinner from "@/components/OrbitSpinner";

export default function LoginPage() {
  const router = useRouter();
  const [supabase, setSupabase] = useState<any>(null);
  const [agree, setAgree] = useState(false);
  const [isLogin, setIsLogin] = useState(true);
  const [showPassword, setShowPassword] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [otpRequired, setOtpRequired] = useState(false);
  const [otp, setOtp] = useState("");
  const [otpMessage, setOtpMessage] = useState("");
  const [formData, setFormData] = useState({ name: "", company: "", email: "", password: "" });

  // Initialize Supabase safely
  useEffect(() => {
    if (process.env.NEXT_PUBLIC_SUPABASE_URL && process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY) {
      const client = createBrowserClient(
        process.env.NEXT_PUBLIC_SUPABASE_URL,
        process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
      );
      setSupabase(client);
    }
    const params = new URLSearchParams(window.location.search);
    const email = params.get("email");
    if (params.get("verify") === "1" && email) {
      setFormData(current => ({ ...current, email }));
      setIsLogin(false);
      setOtpRequired(true);
      setOtpMessage("Enter the six-digit verification code sent to your email.");
    }
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!supabase) { setErrorMsg("Auth system is loading. Please try again."); return; }
    
    setIsLoading(true); 
    setErrorMsg(null);

    try {
      if (isLogin) {
        // REAL LOGIN
        const { data, error } = await supabase.auth.signInWithPassword({
          email: formData.email, 
          password: formData.password 
        });
        if (error) {
          if (error.message.toLowerCase().includes("email not confirmed")) {
            setIsLogin(false);
            setOtpRequired(true);
            setOtpMessage("Enter the six-digit verification code sent to your email.");
            return;
          }
          throw error;
        }
        if (!data.user?.email_confirmed_at) {
          await supabase.auth.signOut();
          setIsLogin(false);
          setOtpRequired(true);
          setOtpMessage("Enter the six-digit verification code sent to your email.");
          return;
        }
        router.push("/dashboard");
      } else {
        // REAL SIGN UP
        const { data, error } = await supabase.auth.signUp({ 
          email: formData.email, 
          password: formData.password,
          options: {
            data: { full_name: formData.name, company_name: formData.company },
          }
        });
        if (error) throw error;
        
        if (data.session?.user.email_confirmed_at) {
          await syncVerifiedProfile(data.session.access_token);
        } else {
          setOtpRequired(true);
          setOtpMessage("Enter the six-digit verification code sent to your email.");
        }
      }
    } catch (err: any) {
      setErrorMsg(err.message || "Authentication failed. Please check your credentials.");
    } finally {
      setIsLoading(false);
    }
  };

  const syncVerifiedProfile = async (accessToken: string) => {
    const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
    const response = await fetch(`${backendUrl}/api/auth/sync`, {
      method: "POST",
      headers: { Authorization: `Bearer ${accessToken}` },
    });
    if (!response.ok) throw new Error("Email verified, but your profile could not be initialized. Please sign in again.");
    router.push("/dashboard");
  };

  const verifySignupOtp = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!supabase || !/^\d{6}$/.test(otp)) return;
    setIsLoading(true);
    setErrorMsg(null);
    try {
      const { data, error } = await supabase.auth.verifyOtp({
        email: formData.email.trim(),
        token: otp,
        type: "signup",
      });
      if (error) throw error;
      if (!data.session?.access_token || !data.user?.email_confirmed_at) {
        throw new Error("The code was accepted but the verified session is unavailable. Sign in again.");
      }
      await syncVerifiedProfile(data.session.access_token);
    } catch (error) {
      setErrorMsg(error instanceof Error ? error.message : "The verification code could not be confirmed.");
    } finally {
      setIsLoading(false);
    }
  };

  const resendSignupOtp = async () => {
    if (!supabase || isLoading) return;
    setIsLoading(true);
    setErrorMsg(null);
    try {
      const { error } = await supabase.auth.resend({
        type: "signup",
        email: formData.email.trim(),
        options: { data: { full_name: formData.name, company_name: formData.company } },
      });
      if (error) throw error;
      setOtp("");
      setOtpMessage("A new six-digit code has been sent to your email.");
    } catch (error) {
      setErrorMsg(error instanceof Error ? error.message : "Could not resend your verification code.");
    } finally {
      setIsLoading(false);
    }
  };

  const handleGoogleLogin = async () => {
    if (!supabase) { setErrorMsg("Auth system is loading..."); return; }
    setIsLoading(true); setErrorMsg(null);
    try {
      const { error } = await supabase.auth.signInWithOAuth({ 
        provider: 'google', 
        options: { redirectTo: `${window.location.origin}/auth/callback?next=/dashboard` } 
      });
      if (error) throw error;
    } catch (err: any) { 
      setErrorMsg(err.message || 'Google login failed.'); 
      setIsLoading(false); 
    }
  };

  return (
    <div className="min-h-screen w-full flex bg-white">
      
      {/* Left Side - Branding (Dark) */}
      <div className="hidden lg:flex w-1/2 bg-slate-950 flex-col justify-between p-12 relative overflow-hidden">
        <div className="absolute top-0 left-0 w-full h-full bg-gradient-to-br from-sky-900/40 via-slate-950 to-slate-950 z-0"></div>
        <div className="absolute -top-40 -left-40 w-96 h-96 bg-sky-500/20 rounded-full blur-3xl"></div>
        <div className="absolute bottom-0 right-0 w-96 h-96 bg-indigo-500/20 rounded-full blur-3xl"></div>

        <div className="relative z-10 flex items-center gap-2">
          <ShieldCheck className="text-sky-500 w-10 h-10" />
          <span className="text-2xl font-extrabold text-white">FalcTrust</span>
        </div>

        <div className="relative z-10 max-w-lg">
          <h1 className="text-4xl font-extrabold text-white leading-tight mb-6">
            Enterprise Trade Compliance, <span className="text-sky-400">Automated.</span>
          </h1>
          <p className="text-slate-400 text-lg mb-8">
            Streamline your UCP 600 document checks, sanctions screening, and cross-matching with strict AI rules.
          </p>
        </div>
        <div className="relative z-10 text-slate-600 text-sm">© {new Date().getFullYear()} FalcTrust. All rights reserved.</div>
      </div>

      {/* Right Side - Form (Light) */}
      <div className="w-full lg:w-1/2 flex items-center justify-center bg-slate-50 p-6 sm:p-12">
        <div className="w-full max-w-md space-y-8">
          
          <div className="text-center lg:text-left">
            <h2 className="text-3xl font-extrabold text-slate-900 tracking-tight">
              {isLogin ? "Welcome back" : "Create an account"}
            </h2>
            <p className="text-sm text-slate-500 mt-2">
              {isLogin ? "Enter your credentials to access your workspace." : "Sign up to start automating your compliance checks."}
            </p>
          </div>

          <div className="bg-white p-6 sm:p-8 rounded-3xl shadow-sm border border-slate-200">
            
            {!otpRequired && <button onClick={handleGoogleLogin} disabled={isLoading} className="w-full flex items-center justify-center gap-3 py-3 border border-slate-300 rounded-xl hover:bg-slate-50 transition-colors font-semibold text-sm text-slate-700">
              <svg className="w-5 h-5" viewBox="0 0 24 24"><path d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z" fill="#4285F4"/><path d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z" fill="#34A853"/><path d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z" fill="#FBBC05"/><path d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z" fill="#EA4335"/></svg>
              Continue with Google
            </button>}

            {!otpRequired && <div className="flex items-center gap-4 my-6">
              <div className="h-px bg-slate-200 flex-1"></div>
              <span className="text-xs text-slate-400 font-semibold uppercase">Or continue with email</span>
              <div className="h-px bg-slate-200 flex-1"></div>
            </div>}

            {errorMsg && (
              <div className="mb-4 bg-red-50 border border-red-200 rounded-xl p-3 flex items-start gap-2">
                <AlertCircle className="text-red-500 shrink-0 mt-0.5" size={16} />
                <p className="text-xs text-red-600 font-medium">{errorMsg}</p>
              </div>
            )}

            {otpRequired ? (
              <form onSubmit={verifySignupOtp} className="space-y-5">
                <div className="text-center">
                  <MailCheck className="mx-auto mb-3 h-10 w-10 text-sky-700" />
                  <h3 className="text-lg font-extrabold text-slate-900">Verify your email</h3>
                  <p className="mt-1 text-sm text-slate-600">We sent a six-digit code to <strong className="text-slate-800">{formData.email}</strong>.</p>
                </div>
                <label htmlFor="signup-otp" className="block text-center text-xs font-bold uppercase tracking-wider text-slate-600">Verification code</label>
                <input id="signup-otp" type="text" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6}
                  value={otp} onChange={event => setOtp(event.target.value.replace(/\D/g, "").slice(0, 6))}
                  required aria-label="Six-digit verification code"
                  className="mx-auto block w-full max-w-[280px] rounded-xl border-2 border-slate-300 bg-slate-50 px-4 py-4 text-center font-mono text-3xl font-bold tracking-[0.55em] text-slate-950 outline-none focus:border-sky-600 focus:ring-4 focus:ring-sky-100" />
                {otpMessage && <p role="status" className="text-center text-sm text-slate-600">{otpMessage}</p>}
                <button type="submit" disabled={isLoading || otp.length !== 6}
                  className="flex w-full items-center justify-center gap-2 rounded-xl bg-sky-700 py-3 font-bold text-white disabled:bg-slate-300">
                  {isLoading ? <OrbitSpinner size="sm" color="white" /> : "Verify & open workspace"}
                </button>
                <button type="button" onClick={resendSignupOtp} disabled={isLoading}
                  className="flex w-full items-center justify-center gap-2 py-2 text-sm font-bold text-sky-800 hover:underline disabled:text-slate-400">
                  <RefreshCw className="h-4 w-4" /> Resend 6-Digit Code
                </button>
                <button type="button" onClick={() => { setOtpRequired(false); setOtp(""); setOtpMessage(""); setIsLogin(true); }}
                  className="w-full py-1 text-sm font-semibold text-slate-600 hover:text-slate-900">Back to sign in</button>
              </form>
            ) : <form onSubmit={handleSubmit} className="space-y-4">
              {!isLogin && (
                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1.5">Full Name</label>
                  <div className="relative">
                    <User className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-slate-400" />
                    <input type="text" required placeholder="John Doe" value={formData.name} onChange={(e) => setFormData({...formData, name: e.target.value})} className="w-full pl-10 pr-4 py-3 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 transition-all" />
                  </div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1.5 mt-4">Company Name</label>
                  <input type="text" required placeholder="Acme Trading Ltd" value={formData.company} onChange={(e) => setFormData({...formData, company: e.target.value})} className="w-full px-4 py-3 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 transition-all" />
                </div>
              )}
              
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1.5">Email Address</label>
                <div className="relative">
                  <Mail className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-slate-400" />
                  <input type="email" required placeholder="name@company.com" value={formData.email} onChange={(e) => setFormData({...formData, email: e.target.value})} className="w-full pl-10 pr-4 py-3 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 transition-all" />
                </div>
              </div>

              <div>
                <div className="flex justify-between items-center mb-1.5">
                  <label className="block text-sm font-semibold text-slate-700">Password</label>
                  {isLogin && <a href="#" className="text-xs text-sky-600 font-semibold hover:underline">Forgot password?</a>}
                </div>
                <div className="relative">
                  <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-slate-400" />
                  <input type={showPassword ? "text" : "password"} required placeholder="••••••••" value={formData.password} onChange={(e) => setFormData({...formData, password: e.target.value})} className="w-full pl-10 pr-10 py-3 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 transition-all" />
                  <button type="button" onClick={() => setShowPassword(!showPassword)} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600">
                    {showPassword ? <EyeOff className="w-5 h-5" /> : <Eye className="w-5 h-5" />}
                  </button>
                </div>
              </div>

              <label className="flex items-start gap-2 text-xs text-slate-600 mb-3">
                <input type="checkbox" required checked={agree} onChange={(e) => setAgree(e.target.checked)} className="mt-0.5 w-4 h-4 accent-sky-600" />
                <span>I agree to the <a href="/terms" target="_blank" className="text-sky-600 font-semibold underline">Terms of Service</a>, <a href="/privacy" target="_blank" className="text-sky-600 font-semibold underline">Privacy Policy</a> and <a href="/disclaimer" target="_blank" className="text-sky-600 font-semibold underline">Disclaimer</a>. My documents are processed automatically and deleted immediately after analysis.</span>
              </label>
              <button type="submit" disabled={isLoading} className="w-full flex items-center justify-center gap-2 py-3 bg-sky-600 hover:bg-sky-700 text-white font-bold rounded-xl transition-colors shadow-sm disabled:opacity-70 mt-2">
                {isLoading ? (
                  <OrbitSpinner size="sm" color="white" />
                ) : (
                  <>{isLogin ? "Sign In" : "Create Account"} <ArrowRight className="w-4 h-4" /></>
                )}
              </button>
            </form>}
          </div>

          {!otpRequired && <p className="text-center text-sm text-slate-600">
            {isLogin ? "Don't have an account? " : "Already have an account? "}
            <button onClick={() => setIsLogin(!isLogin)} className="font-bold text-sky-600 hover:underline">
              {isLogin ? "Sign up" : "Log in"}
            </button>
          </p>}
        </div>
      </div>
    </div>
  );
}
