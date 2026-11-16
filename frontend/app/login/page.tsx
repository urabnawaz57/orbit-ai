'use client';
import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { createClientComponentClient } from '@supabase/auth-helpers-nextjs';
import { ShieldCheck, AlertCircle, Mail, Lock, ArrowRight } from 'lucide-react';

export default function LoginPage() {
  const router = useRouter();
  const supabase = createClientComponentClient();
  const [isLogin, setIsLogin] = useState(true);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleEmailAuth = async (e: React.FormEvent) => {
    e.preventDefault(); setIsLoading(true); setErrorMsg(null);
    try {
      if (isLogin) {
        const { error } = await supabase.auth.signInWithPassword({ email, password });
        if (error) throw error; router.push('/dashboard');
      } else {
        const { data, error } = await supabase.auth.signUp({ email, password });
        if (error) throw error;
        if (!data.session) { alert("Please check your email to verify your account."); setIsLoading(false); return; }
        router.push('/dashboard');
      }
    } catch (err: any) { setErrorMsg(err.message || 'Authentication failed.'); } 
    finally { setIsLoading(false); }
  };

  const handleGoogleLogin = async () => {
    setIsLoading(true); setErrorMsg(null);
    try {
      const { error } = await supabase.auth.signInWithOAuth({ provider: 'google', options: { redirectTo: `${window.location.origin}/auth/callback?next=/dashboard` } });
      if (error) throw error;
    } catch (err: any) { setErrorMsg(err.message || 'Google login failed.'); setIsLoading(false); }
  };

  return (
    <div className="min-h-screen flex bg-slate-950 font-sans">
      <div className="hidden lg:flex lg:w-1/2 relative bg-slate-900 items-center justify-center overflow-hidden">
        <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_center,_var(--tw-gradient-stops))] from-sky-900/40 via-slate-900 to-slate-950"></div>
        <div className="relative z-10 px-12 text-center max-w-lg">
          <div className="flex items-center justify-center gap-3 mb-8"><ShieldCheck size={48} className="text-sky-500" /><span className="text-4xl font-extrabold text-white">Orbit AI</span></div>
        </div>
      </div>
      <div className="w-full lg:w-1/2 flex items-center justify-center p-8 bg-slate-950">
        <div className="max-w-md w-full">
          <h2 className="text-3xl font-bold text-white mb-2">{isLogin ? 'Welcome back' : 'Create an account'}</h2>
          {errorMsg && <div className="mb-6 bg-red-500/10 border border-red-500/50 rounded-xl p-4 flex items-start gap-3"><AlertCircle className="text-red-500 shrink-0 mt-0.5" size={18} /><p className="text-sm text-red-400 font-medium">{errorMsg}</p></div>}
          <form onSubmit={handleEmailAuth} className="space-y-5">
            <div><label className="block text-sm font-medium text-slate-300 mb-2">Email</label><input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} className="w-full px-4 py-3 bg-slate-900 border border-slate-800 rounded-xl text-white focus:ring-2 focus:ring-sky-500" /></div>
            <div><label className="block text-sm font-medium text-slate-300 mb-2">Password</label><input type="password" required value={password} onChange={(e) => setPassword(e.target.value)} className="w-full px-4 py-3 bg-slate-900 border border-slate-800 rounded-xl text-white focus:ring-2 focus:ring-sky-500" /></div>
            <button type="submit" disabled={isLoading} className="w-full bg-sky-600 hover:bg-sky-500 text-white font-bold py-3 rounded-xl">{isLoading ? 'Processing...' : (isLogin ? 'Sign In' : 'Sign Up')}</button>
          </form>
          <button onClick={handleGoogleLogin} disabled={isLoading} className="w-full mt-4 flex items-center justify-center gap-3 bg-white text-slate-900 font-bold py-3 rounded-xl hover:bg-slate-100"><img src="https://www.svgrepo.com/show/475656/google-color.svg" alt="Google" className="w-5 h-5" /> Google Account</button>
        </div>
      </div>
    </div>
  );
}
