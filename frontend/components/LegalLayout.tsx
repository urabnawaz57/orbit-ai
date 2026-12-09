"use client";
import React from "react";
import Link from "next/link";
import { Scale, ShieldCheck, FileWarning, Mail } from "lucide-react";
import { LegalDoc, LEGAL_META } from "@/content/legal";
export default function LegalLayout({ doc }: { doc: LegalDoc }) {
  return (
    <div className="min-h-screen bg-slate-50">
      <header className="bg-slate-900 text-white">
        <div className="max-w-6xl mx-auto px-6 py-10">
          <div className="flex items-center gap-3 text-sky-400 font-extrabold text-lg"><Scale className="w-6 h-6" /> {LEGAL_META.brand}</div>
          <h1 className="text-3xl sm:text-4xl font-extrabold mt-4">{doc.title}</h1>
          <p className="text-slate-300 text-sm mt-3 max-w-3xl">{doc.intro}</p>
          <p className="text-xs text-slate-400 mt-4">Last Updated: {LEGAL_META.effective} · {LEGAL_META.brand}</p>
        </div>
      </header>
      <div className="max-w-6xl mx-auto px-6 py-10 grid grid-cols-1 lg:grid-cols-4 gap-10">
        <nav className="lg:col-span-1">
          <div className="lg:sticky lg:top-6 bg-white rounded-2xl border border-slate-200 p-4 space-y-1">
            <p className="text-[11px] font-bold uppercase tracking-wider text-slate-400 mb-2">On this page</p>
            {doc.sections.map(s => (
              <a key={s.id} href={"#" + s.id} className="block text-xs font-semibold text-slate-600 hover:text-sky-600 py-1">{s.title}</a>
            ))}
          </div>
        </nav>
        <article className="lg:col-span-3 space-y-8">
          {doc.sections.map(s => (
            <section key={s.id} id={s.id} className="bg-white rounded-2xl border border-slate-200 p-6 sm:p-8 scroll-mt-6">
              <h2 className="text-xl font-extrabold text-slate-900">{s.title}</h2>
              <div className="mt-3 mb-4 p-4 rounded-xl bg-sky-50 border border-sky-100 text-sm text-sky-900 font-medium flex gap-2"><ShieldCheck className="w-4 h-4 mt-0.5 shrink-0" /> {s.takeaway}</div>
              {s.paragraphs.map((p, i) => <p key={i} className="text-sm leading-7 text-slate-600 mb-3">{p}</p>)}
              {s.bullets && <ul className="mt-2 space-y-2">{s.bullets.map((b, i) => <li key={i} className="text-sm text-slate-600 flex gap-2"><span className="text-sky-500 font-bold">•</span>{b}</li>)}</ul>}
            </section>
          ))}
          <div className="flex flex-wrap items-center gap-4 text-xs font-bold text-slate-500 pt-4 border-t border-slate-200">
            <Link href="/terms" className="hover:text-sky-600">Terms of Service</Link>
            <Link href="/privacy" className="hover:text-sky-600">Privacy Policy</Link>
            <Link href="/disclaimer" className="hover:text-sky-600">Disclaimer</Link>
            <span className="flex items-center gap-1 ml-auto"><Mail className="w-3.5 h-3.5" /> {LEGAL_META.contact}</span>
          </div>
          <p className="text-[11px] text-slate-400 pb-10">© {new Date().getFullYear()} {LEGAL_META.operator}. All rights reserved.</p>
        </article>
      </div>
    </div>
  );
}
