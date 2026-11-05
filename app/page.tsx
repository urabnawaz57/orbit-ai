// File: frontend/app/page.tsx
// Purpose: International SaaS Landing Page
"use client";
import Link from "next/link";
import { CheckCircle2, ShieldCheck, Zap, FileText } from "lucide-react";

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-slate-950 text-white selection:bg-sky-500/30">
      {/* Navbar */}
      <nav className="fixed top-0 w-full border-b border-white/10 bg-slate-950/80 backdrop-blur-md z-50">
        <div className="max-w-7xl mx-auto px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-2 font-bold text-xl tracking-tight">
            <div className="w-6 h-6 bg-sky-500 rounded-md"></div>
            ORBIT AI
          </div>
          <div className="flex items-center gap-4">
            <Link href="/login" className="text-sm font-medium text-slate-300 hover:text-white transition">Sign In</Link>
            <Link href="/register" className="text-sm font-bold bg-white text-slate-950 px-4 py-2 rounded-lg hover:bg-slate-200 transition">Start Free Trial</Link>
          </div>
        </div>
      </nav>

      {/* Hero Section */}
      <section className="pt-32 pb-20 px-6">
        <div className="max-w-4xl mx-auto text-center">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-sky-500/10 border border-sky-500/20 text-sky-400 text-xs font-semibold mb-6">
            <span className="flex h-2 w-2 rounded-full bg-sky-500 animate-pulse"></span>
            v1.0 Now Live in Production
          </div>
          <h1 className="text-5xl md:text-7xl font-extrabold tracking-tight mb-6 bg-gradient-to-br from-white to-slate-400 bg-clip-text text-transparent">
            Stop Trade Fraud <br /> with AI Compliance
          </h1>
          <p className="text-lg md:text-xl text-slate-400 mb-10 max-w-2xl mx-auto">
            Upload your Invoice, Packing List, and B/L. Our AI extracts 55+ fields, runs 12-point cross-matching, and screens against 50,000+ global sanctions in seconds.
          </p>
          <div className="flex flex-col sm:flex-row items-center justify-center gap-4">
            <Link href="/register" className="w-full sm:w-auto px-8 py-4 bg-sky-500 hover:bg-sky-400 text-white font-bold rounded-xl transition shadow-lg shadow-sky-500/25">
              Start Free Trial
            </Link>
            <Link href="#features" className="w-full sm:w-auto px-8 py-4 bg-white/5 hover:bg-white/10 text-white font-medium rounded-xl border border-white/10 transition">
              See Features
            </Link>
          </div>
        </div>
      </section>

      {/* Features Section */}
      <section id="features" className="py-24 bg-slate-900 border-y border-white/5">
        <div className="max-w-7xl mx-auto px-6">
          <div className="text-center mb-16">
            <h2 className="text-3xl font-bold mb-4">Everything you need for global trade</h2>
            <p className="text-slate-400">Enterprise-grade compliance, simplified.</p>
          </div>
          <div className="grid md:grid-cols-3 gap-8">
            {[
              { icon: FileText, title: "AI Document Extraction", desc: "Extracts 55+ fields from Invoices, PLs, and B/Ls with 95%+ accuracy using OCR and LLMs." },
              { icon: ShieldCheck, title: "360° Compliance", desc: "Cross-matches amounts, weights, and seals. Screens against OFAC, UN, and EU sanctions." },
              { icon: Zap, title: "Instant Reports", desc: "Generates tamper-proof PDF reports with SHA-256 hashes and QR codes for banks and customs." },
            ].map((f, i) => (
              <div key={i} className="p-8 rounded-2xl bg-slate-950 border border-white/10 hover:border-sky-500/50 transition group">
                <div className="w-12 h-12 bg-sky-500/10 rounded-xl flex items-center justify-center mb-6 group-hover:scale-110 transition">
                  <f.icon className="w-6 h-6 text-sky-400" />
                </div>
                <h3 className="text-xl font-bold mb-3">{f.title}</h3>
                <p className="text-slate-400 text-sm leading-relaxed">{f.desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Pricing Section */}
      <section className="py-24 bg-slate-950">
        <div className="max-w-7xl mx-auto px-6">
          <div className="text-center mb-16">
            <h2 className="text-3xl font-bold mb-4">Simple, transparent pricing</h2>
          </div>
          <div className="grid md:grid-cols-3 gap-8 max-w-5xl mx-auto">
            {[
              { name: "Free", price: "$0", features: ["5 scans / month", "Basic PDF report", "Email support"], cta: "Start Free" },
              { name: "Pro", price: "$29", features: ["500 scans / month", "Full PDF & Excel export", "10 Team members", "API Access"], cta: "Start Pro Trial", popular: true },
              { name: "Enterprise", price: "Custom", features: ["Unlimited scans", "Dedicated account manager", "SLA 99.9%"], cta: "Contact Sales" },
            ].map((p, i) => (
              <div key={i} className={`p-8 rounded-2xl border ${p.popular ? 'border-sky-500 bg-sky-500/5' : 'border-white/10 bg-slate-900'} relative`}>
                {p.popular && <div className="absolute top-0 left-1/2 -translate-x-1/2 -translate-y-1/2 bg-sky-500 text-white px-4 py-1 rounded-full text-xs font-bold">MOST POPULAR</div>}
                <h3 className="text-xl font-bold mb-2">{p.name}</h3>
                <div className="text-4xl font-bold mb-6">{p.price}<span className="text-sm text-slate-400 font-normal">/mo</span></div>
                <ul className="space-y-4 mb-8">
                  {p.features.map((f, j) => (
                    <li key={j} className="flex items-center gap-3 text-sm text-slate-300">
                      <CheckCircle2 className="w-4 h-4 text-sky-500 shrink-0" /> {f}
                    </li>
                  ))}
                </ul>
                <Link href={p.name === "Enterprise" ? "mailto:sales@orbit-ai.com" : "/register"} className={`w-full block text-center py-3 rounded-xl font-bold ${p.popular ? 'bg-sky-500 text-white hover:bg-sky-400' : 'bg-white/10 text-white hover:bg-white/20'} transition`}>
                  {p.cta}
                </Link>
              </div>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
