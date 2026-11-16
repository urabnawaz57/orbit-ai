'use client';
import Link from 'next/link';
import { ShieldCheck, FileSearch, CheckCircle2, ShieldAlert, ArrowRight } from 'lucide-react';
export default function LandingPage() {
  return (
    <div className="min-h-screen bg-slate-950 text-slate-50 font-sans selection:bg-sky-500/30">
      <nav className="sticky top-0 z-50 border-b border-slate-800 bg-slate-950/80 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between">
          <div className="flex items-center gap-2"><ShieldCheck className="text-sky-500" size={28} /><span className="text-xl font-extrabold tracking-tight">Orbit AI</span></div>
          <div className="flex items-center gap-4"><Link href="/login" className="text-sm font-medium text-slate-300 hover:text-white">Log in</Link><Link href="/login" className="bg-white text-slate-950 hover:bg-slate-200 px-4 py-2 rounded-lg text-sm font-bold">Get Started</Link></div>
        </div>
      </nav>
      <section className="relative pt-32 pb-24 overflow-hidden">
        <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_top,_var(--tw-gradient-stops))] from-sky-900/30 via-slate-950 to-slate-950"></div>
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative text-center">
          <h1 className="text-5xl md:text-7xl font-extrabold tracking-tight mb-8 leading-tight">AI-Powered Global Trade<br /><span className="text-transparent bg-clip-text bg-gradient-to-r from-sky-400 to-blue-600">Compliance. Zero Penalties.</span></h1>
          <p className="text-lg md:text-xl text-slate-400 max-w-2xl mx-auto mb-10">Automate UCP 600 checks, extract 55+ fields from trade documents, and screen against global sanctions in seconds.</p>
          <Link href="/login" className="inline-flex items-center justify-center gap-2 bg-sky-600 hover:bg-sky-500 text-white px-8 py-4 rounded-xl font-bold text-lg transition-all shadow-lg shadow-sky-500/25">Start Free Trial <ArrowRight size={20} /></Link>
        </div>
      </section>
    </div>
  );
}
