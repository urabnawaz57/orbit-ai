"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Lock, Search, ShieldCheck } from "lucide-react";
import { createBrowserClient } from "@supabase/ssr";

type Rule = { rule_id: string; title: string; desc?: string; docs?: string; severity: string; core: boolean; locked?: boolean; enabled: boolean };
const profiles = [
  "Standard Exporter / Shipper",
  "Freight Forwarder",
  "L/C & Banking Specialist",
  "Customs Clearing Agent",
];
const api = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const supabase = () => createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);

export default function RulesPage() {
  const [rules, setRules] = useState<Rule[]>([]);
  const [query, setQuery] = useState("");
  const [profile, setProfile] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const { data: { session } } = await supabase().auth.getSession();
      if (!session?.access_token) throw new Error("Sign in to manage your compliance rules.");
      const response = await fetch(`${api}/api/rules`, { headers: { Authorization: `Bearer ${session.access_token}` } });
      if (!response.ok) throw new Error("The rules library could not be loaded.");
      setRules((await response.json()).rules || []);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The rules library could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setProfile(localStorage.getItem("falctrust_business_profile") || "");
    void refresh();
  }, [refresh]);

  const toggle = async (rule: Rule) => {
    try {
      const { data: { session } } = await supabase().auth.getSession();
      if (!session?.access_token) throw new Error("Sign in again to update rules.");
      const response = await fetch(`${api}/api/rules/toggle`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${session.access_token}` },
        body: JSON.stringify({ rule_id: rule.rule_id, enabled: !rule.enabled }),
      });
      if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        throw new Error(result.detail || "This rule could not be changed.");
      }
      await refresh();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "This rule could not be changed.");
    }
  };

  const filtered = useMemo(() => rules.filter(rule =>
    `${rule.title} ${rule.rule_id} ${rule.desc || ""}`.toLowerCase().includes(query.toLowerCase())
  ), [rules, query]);
  const core = filtered.filter(rule => rule.core);
  const additional = filtered.filter(rule => !rule.core && !rule.locked);
  const activeForUser = rules.filter(rule => rule.enabled).length;

  const selectProfile = (value: string) => {
    setProfile(value);
    localStorage.setItem("falctrust_business_profile", value);
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-4 sm:p-8">
      <header>
        <p className="text-xs font-bold uppercase tracking-[0.18em] text-sky-700">Compliance controls</p>
        <h1 className="mt-2 text-3xl font-extrabold text-slate-950">Your rules library</h1>
        <p className="mt-2 text-sm text-slate-600">Configure optional checks for your workflow. Core integrity rules stay enabled.</p>
      </header>

      <section aria-label="Rule summary" className="grid gap-3 sm:grid-cols-3">
        {[
          { label: "Total engine rules", value: 103, tone: "text-slate-950" },
          { label: "Always on (locked)", value: 40, tone: "text-emerald-800" },
          { label: "Active for you", value: activeForUser, tone: "text-sky-800" },
        ].map(card => (
          <div key={card.label} className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
            <p className="text-xs font-bold uppercase tracking-wide text-slate-600">{card.label}</p>
            <p className={`mt-1 text-2xl font-extrabold ${card.tone}`}>{loading ? "—" : card.value}</p>
          </div>
        ))}
      </section>

      {!profile && (
        <section className="rounded-2xl border border-sky-200 bg-sky-50 p-5 sm:p-6">
          <label htmlFor="business-profile" className="block text-base font-bold text-slate-900">Set your business profile</label>
          <p className="mt-1 text-sm text-slate-700">Choose the role that best describes your team to tailor the rules guidance.</p>
          <select id="business-profile" value={profile} onChange={event => selectProfile(event.target.value)}
            className="mt-4 w-full rounded-xl border border-sky-300 bg-white px-4 py-3 text-sm font-semibold text-slate-900 sm:max-w-md">
            <option value="">Select a business profile</option>
            {profiles.map(item => <option key={item} value={item}>{item}</option>)}
          </select>
        </section>
      )}
      {profile && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4">
          <p className="text-sm text-slate-700">Business profile: <strong className="text-slate-950">{profile}</strong></p>
          <button type="button" onClick={() => selectProfile("")} className="text-sm font-bold text-sky-700 hover:underline">Change profile</button>
        </div>
      )}

      <label className="relative block">
        <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
        <input value={query} onChange={event => setQuery(event.target.value)} placeholder="Search rules by name or document..."
          className="w-full rounded-xl border border-slate-300 bg-white py-3 pl-10 pr-4 text-sm text-slate-900 outline-none focus:border-sky-600 focus:ring-2 focus:ring-sky-100" />
      </label>

      {error && <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm font-semibold text-rose-800">{error}</p>}
      {loading && <p className="py-8 text-center text-sm font-semibold text-slate-600">Loading your rules…</p>}
      {!loading && (
        <>
          <details className="rounded-xl border border-emerald-200 bg-emerald-50">
            <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-4 text-sm font-bold text-emerald-950">
              <ShieldCheck className="h-5 w-5 shrink-0 text-emerald-800" />
              View the 40 always-on core integrity rules
              <span className="ml-auto rounded-full bg-white px-2.5 py-1 text-xs font-bold text-emerald-900">Read only</span>
            </summary>
            <div className="grid gap-3 p-4 pt-0 sm:grid-cols-2">
              {core.map(rule => <RuleCard key={rule.rule_id} rule={rule} onToggle={toggle} />)}
            </div>
          </details>
          <section aria-labelledby="additional-rules-title">
            <h2 id="additional-rules-title" className="mb-3 text-lg font-extrabold text-slate-950">Additional rules</h2>
            <div className="grid gap-3 sm:grid-cols-2">
              {additional.map(rule => <RuleCard key={rule.rule_id} rule={rule} onToggle={toggle} />)}
              {!additional.length && <p className="text-sm text-slate-600">No additional rules match your search.</p>}
            </div>
          </section>
        </>
      )}
    </div>
  );
}

function RuleCard({ rule, onToggle }: { rule: Rule; onToggle: (rule: Rule) => void }) {
  const locked = rule.core || rule.locked;
  return (
    <article className="flex min-w-0 items-start justify-between gap-4 rounded-xl border border-slate-200 bg-white p-4">
      <div className="min-w-0">
        <h3 className="font-bold text-slate-950">{rule.title}</h3>
        <p className="mt-1 text-sm leading-5 text-slate-700">{rule.desc || rule.docs || rule.rule_id}</p>
        <p className="mt-2 font-mono text-[11px] text-slate-500">{rule.rule_id}</p>
      </div>
      {locked ? (
        <span className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-emerald-100 px-2.5 py-1.5 text-xs font-bold text-emerald-900"><Lock className="h-3.5 w-3.5" /> Always on</span>
      ) : (
        <button type="button" role="switch" aria-checked={rule.enabled} aria-label={`${rule.enabled ? "Disable" : "Enable"} ${rule.title}`}
          onClick={() => onToggle(rule)} className={`relative mt-1 inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors ${rule.enabled ? "bg-emerald-700" : "bg-slate-400"}`}>
          <span className={`inline-block h-4 w-4 rounded-full bg-white transition-transform ${rule.enabled ? "translate-x-6" : "translate-x-1"}`} />
        </button>
      )}
    </article>
  );
}
