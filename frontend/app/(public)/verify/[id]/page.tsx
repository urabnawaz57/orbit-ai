'use client';

import { useEffect, useState } from 'react';

interface VerifyData {
  status: string;
  analysis_id: string;
  hash: string;
  timestamp: string | null;
  document_count: number;
  document_types: string[];
  verdict: "PASSED" | "REVIEW" | "FAILED";
  risk_score: string;
  summary_counts: { passed: number; warnings: number; failures: number };
  rule_findings: Array<{ rule_id: string; title: string; status: string }>;
}

type PageState = 'loading' | 'authentic' | 'invalid';

export default function VerifyPage({ params }: { params: { id: string } }) {
  const [state, setState] = useState<PageState>('loading');
  const [data, setData] = useState<VerifyData | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let cancelled = false;
    document.title = 'Verifying... | FalcTrust';

    const run = async () => {
      try {
        const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
        const res = await fetch(`${apiBase}/api/verify/${params.id}`);

        if (res.status === 200) {
          const json: VerifyData = await res.json();
          if (cancelled) return;
          setData(json);
          setState('authentic');
          document.title = 'Authentic ✅ | FalcTrust';
        } else {
          if (cancelled) return;
          setState('invalid');
          document.title = 'Tampered ❌ | FalcTrust';
        }
      } catch {
        if (cancelled) return;
        setState('invalid');
        document.title = 'Tampered ❌ | FalcTrust';
      }
    };

    run();
    return () => {
      cancelled = true;
    };
  }, [params.id]);

  const copyHash = async () => {
    if (!data?.hash) return;
    try {
      await navigator.clipboard.writeText(data.hash);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {}
  };

  const riskScore = data ? parseInt(data.risk_score, 10) || 0 : 0;
  const isHighRisk = riskScore > 50;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col print:bg-white print:text-black">
      <header className="border-b border-slate-800 bg-slate-900/80 backdrop-blur sticky top-0 z-10 print:hidden">
        <div className="max-w-3xl mx-auto px-4 py-3 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <div className="w-8 h-8 shrink-0 rounded-full bg-gradient-to-br from-emerald-400 to-blue-500 flex items-center justify-center text-slate-950 font-bold text-sm">
              O
            </div>
            <span className="font-bold tracking-tight text-lg">FalcTrust</span>
            <span className="text-xs text-slate-500 hidden sm:inline truncate">
              | Verification Portal
            </span>
          </div>
          <div className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-emerald-500/10 border border-emerald-500/30 shrink-0">
            <span className="relative flex h-2 w-2">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
              <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500" />
            </span>
            <span className="text-xs font-medium text-emerald-400 whitespace-nowrap">
              Secure Connection
            </span>
          </div>
        </div>
      </header>

      <main className="flex-1 w-full max-w-3xl mx-auto px-4 py-8 sm:py-12">
        {state === 'loading' && (
          <div className="flex flex-col items-center justify-center py-24 text-center">
            <div className="w-16 h-16 border-4 border-slate-700 border-t-emerald-500 rounded-full animate-spin mb-6" />
            <h1 className="text-xl font-semibold mb-3">
              Verifying Document Authenticity
            </h1>
            <p className="text-sm text-slate-400 mb-4">
              Please wait while we check our secure database...
            </p>
            <div className="font-mono text-xs bg-slate-900 border border-slate-800 rounded px-4 py-2 text-slate-300 break-all max-w-full">
              ID: {params.id}
            </div>
          </div>
        )}

        {state === 'authentic' && data && (
          <div className="space-y-6">
            <div className="text-center">
              <div className="w-24 h-24 mx-auto rounded-full bg-emerald-500/15 border-2 border-emerald-500/40 flex items-center justify-center mb-4 print:border-emerald-600">
                <svg className="w-14 h-14 text-emerald-400" fill="none" stroke="currentColor" viewBox="0 0 24 24" strokeWidth={3} aria-hidden="true">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                </svg>
              </div>
              <h1 className="text-xl sm:text-3xl font-bold text-emerald-400 tracking-tight">
                VERIFIED BY FALCTRUST PROTOCOL
              </h1>
              <p className="text-sm text-slate-400 mt-2">
                This document has been verified against our secure database.
              </p>
            </div>

            <div className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden print:bg-white print:border-slate-300">
              <div className="px-4 sm:px-6 py-3 border-b border-slate-800 bg-slate-900/50 print:bg-slate-100">
                <h2 className="text-sm font-semibold text-slate-300 uppercase tracking-wider print:text-black">
                  Verification Details
                </h2>
              </div>
              <dl className="divide-y divide-slate-800 print:divide-slate-300">
                <div className="px-4 sm:px-6 py-3 grid grid-cols-3 gap-2">
                  <dt className="text-sm text-slate-500">Report ID</dt>
                  <dd className="col-span-2 text-sm font-mono text-slate-200 break-all print:text-black">
                    {data.analysis_id}
                  </dd>
                </div>
                <div className="px-4 sm:px-6 py-3 grid grid-cols-3 gap-2">
                  <dt className="text-sm text-slate-500">Timestamp</dt>
                  <dd className="col-span-2 text-sm text-slate-200 print:text-black">
                    {data.timestamp ? new Date(data.timestamp).toISOString() : "Unavailable"}
                  </dd>
                </div>
                <div className="px-4 sm:px-6 py-3 grid grid-cols-3 gap-2">
                  <dt className="text-sm text-slate-500">Documents</dt>
                  <dd className="col-span-2 text-sm text-slate-200 print:text-black">
                    {data.document_count}{data.document_types.length ? ` · ${data.document_types.join(", ")}` : ""}
                  </dd>
                </div>
                <div className="px-4 sm:px-6 py-3 grid grid-cols-3 gap-2">
                  <dt className="text-sm text-slate-500">Verdict</dt>
                  <dd className={`col-span-2 text-sm font-bold ${data.verdict === "PASSED" ? "text-emerald-400" : data.verdict === "FAILED" ? "text-rose-400" : "text-amber-300"}`}>
                    {data.verdict}
                  </dd>
                </div>
                <div className="px-4 sm:px-6 py-3 grid grid-cols-3 gap-2 items-center">
                  <dt className="text-sm text-slate-500">Risk Score</dt>
                  <dd className="col-span-2">
                    <span className={`inline-flex items-center gap-2 px-3 py-1 rounded-full text-sm font-bold border ${isHighRisk ? 'bg-red-500/15 text-red-400 border-red-500/30' : 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30'}`}>
                      <span className={`w-2 h-2 rounded-full ${isHighRisk ? 'bg-red-400' : 'bg-emerald-400'}`} />
                      {data.risk_score} / 100 {isHighRisk ? '(High Risk)' : '(Low Risk)'}
                    </span>
                  </dd>
                </div>
              </dl>
            </div>

            <div className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden print:bg-white print:border-slate-300">
              <div className="px-4 sm:px-6 py-3 border-b border-slate-800">
                <h2 className="text-sm font-semibold text-slate-300 uppercase tracking-wider print:text-black">
                  Compliance Summary
                </h2>
              </div>
              <dl className="grid grid-cols-3 gap-2 p-4 text-center">
                <div className="rounded-lg bg-emerald-500/10 p-3"><dt className="text-xs text-emerald-300">PASSED</dt><dd className="text-xl font-bold text-emerald-300">{data.summary_counts.passed}</dd></div>
                <div className="rounded-lg bg-amber-500/10 p-3"><dt className="text-xs text-amber-300">WARNINGS</dt><dd className="text-xl font-bold text-amber-300">{data.summary_counts.warnings}</dd></div>
                <div className="rounded-lg bg-rose-500/10 p-3"><dt className="text-xs text-rose-300">FAILURES</dt><dd className="text-xl font-bold text-rose-300">{data.summary_counts.failures}</dd></div>
              </dl>
              {data.rule_findings.length > 0 && (
                <div className="max-h-72 overflow-y-auto border-t border-slate-800">
                  {data.rule_findings.map((finding, index) => (
                    <div key={`${finding.rule_id}-${index}`} className="flex items-center justify-between gap-3 px-4 sm:px-6 py-2 border-b border-slate-800/70 last:border-0">
                      <span className="min-w-0 text-xs text-slate-300"><span className="font-mono text-slate-500">{finding.rule_id}</span> · {finding.title}</span>
                      <span className="shrink-0 text-[10px] font-bold text-slate-200">{finding.status}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden print:bg-white print:border-slate-300">
              <div className="px-4 sm:px-6 py-3 border-b border-slate-800 bg-slate-900/50 print:bg-slate-100 flex items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-slate-300 uppercase tracking-wider print:text-black">
                  SHA-256 Hash
                </h2>
                <button onClick={copyHash} className={`text-xs px-3 py-1.5 rounded-md font-medium transition-colors print:hidden ${copied ? 'bg-emerald-500 text-slate-950' : 'bg-slate-800 text-slate-300 hover:bg-slate-700'}`}>
                  {copied ? 'Copied!' : 'Copy Hash'}
                </button>
              </div>
              <div className="px-4 sm:px-6 py-4">
                <code className="block font-mono text-xs sm:text-sm text-emerald-300 bg-slate-950 border border-slate-800 rounded-md p-3 break-all leading-relaxed print:text-black print:bg-slate-50 print:border-slate-300">
                  {data.hash}
                </code>
              </div>
            </div>

            <button onClick={() => window.print()} className="w-full inline-flex items-center justify-center gap-2 bg-slate-800 hover:bg-slate-700 text-slate-200 font-medium px-4 py-3 rounded-lg transition-colors print:hidden">
              <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M17 17h2a2 2 0 002-2v-4a2 2 0 00-2-2H5a2 2 0 00-2 2v4a2 2 0 002 2h2m2 4h6a2 2 0 002-2v-4a2 2 0 00-2-2H9a2 2 0 00-2 2v4a2 2 0 002 2zm8-12V5a2 2 0 00-2-2H9a2 2 0 00-2 2v4h10z" />
              </svg>
              Print / Save Report
            </button>
          </div>
        )}

        {state === 'invalid' && (
          <div className="space-y-6">
            <div className="text-center">
              <div className="w-24 h-24 mx-auto rounded-full bg-red-500/15 border-2 border-red-500/40 flex items-center justify-center mb-4 print:border-red-600">
                <svg className="w-14 h-14 text-red-400" fill="none" stroke="currentColor" viewBox="0 0 24 24" strokeWidth={3} aria-hidden="true">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                </svg>
              </div>
              <h1 className="text-2xl sm:text-3xl font-bold text-red-400 tracking-tight">
                INVALID / TAMPERED DOCUMENT
              </h1>
            </div>

            <div className="bg-red-500/10 border border-red-500/30 rounded-xl p-5 sm:p-6 print:bg-red-50 print:border-red-300">
              <div className="flex gap-3">
                <svg className="w-5 h-5 text-red-400 flex-shrink-0 mt-0.5" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
                </svg>
                <div>
                  <h2 className="font-semibold text-red-300 mb-2 print:text-red-700">
                    Strict Warning
                  </h2>
                  <p className="text-sm text-red-200/90 leading-relaxed print:text-red-900">
                    This document could not be found in our secure database. It may be forged, tampered with, or not officially issued by FalcTrust. Do not proceed with this transaction without manual verification.
                  </p>
                </div>
              </div>
            </div>

            <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 sm:p-6 print:bg-white print:border-slate-300">
              <h3 className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                Scanned ID
              </h3>
              <code className="block font-mono text-xs sm:text-sm text-red-300 bg-slate-950 border border-slate-800 rounded-md p-3 break-all print:text-black print:bg-slate-50 print:border-slate-300">
                {params.id}
              </code>
            </div>

            <button onClick={() => window.print()} className="w-full inline-flex items-center justify-center gap-2 bg-slate-800 hover:bg-slate-700 text-slate-200 font-medium px-4 py-3 rounded-lg transition-colors print:hidden">
              <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M17 17h2a2 2 0 002-2v-4a2 2 0 00-2-2H5a2 2 0 00-2 2v4a2 2 0 002 2h2m2 4h6a2 2 0 002-2v-4a2 2 0 00-2-2H9a2 2 0 00-2 2v4a2 2 0 002 2zm8-12V5a2 2 0 00-2-2H9a2 2 0 00-2 2v4h10z" />
              </svg>
              Print / Save Report
            </button>
          </div>
        )}
      </main>

      <footer className="border-t border-slate-800 bg-slate-900/60 py-5 print:hidden">
        <div className="max-w-3xl mx-auto px-4 text-center space-y-2">
          <p className="text-xs text-slate-500 flex items-center justify-center gap-1.5">
            <svg className="w-3 h-3 text-emerald-500" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z" />
            </svg>
            End-to-End Encrypted Verification
          </p>
          <p className="text-xs text-slate-600">Protected by FalcTrust © 2026</p>
        </div>
      </footer>
    </div>
  );
}