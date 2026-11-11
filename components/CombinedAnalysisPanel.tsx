"use client";

import React, { useState } from "react";
import { CheckCircle, XCircle, AlertTriangle, Download, RefreshCw, ShieldCheck, Activity, FileText, Search, Loader2, Database, AlertCircle } from "lucide-react";

interface Props {
  result: any;
  pdfBase64?: string | null; // Made optional so it doesn't crash if missing
  onReset: () => void;
}

type Tab = "compliance" | "cross_match" | "extracted";

export default function CombinedAnalysisPanel({ result, pdfBase64, onReset }: Props) {
  const [activeTab, setActiveTab] = useState<Tab>("compliance");
  const [isDownloading, setIsDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  if (!result) return null;

  const overall = result.overall || "REVIEW";
  
  const getStatusColor = (status: string) => {
    const s = (status || "").toUpperCase();
    if (s === "PASSED" || s === "PASS") return "text-emerald-600 bg-emerald-50 border-emerald-200";
    if (s === "FAILED" || s === "FAIL" || s === "CRITICAL_FAIL") return "text-rose-600 bg-rose-50 border-rose-200";
    return "text-amber-600 bg-amber-50 border-amber-200";
  };

  const getStatusIcon = (status: string) => {
    const s = (status || "").toUpperCase();
    if (s === "PASSED" || s === "PASS") return <CheckCircle className="w-5 h-5 text-emerald-500" />;
    if (s === "FAILED" || s === "FAIL" || s === "CRITICAL_FAIL") return <XCircle className="w-5 h-5 text-rose-500" />;
    return <AlertTriangle className="w-5 h-5 text-amber-500" />;
  };

  const getHeroBg = (status: string) => {
    const s = (status || "").toUpperCase();
    if (s === "PASSED" || s === "PASS") return "bg-emerald-600";
    if (s === "FAILED" || s === "FAIL") return "bg-rose-600";
    return "bg-amber-500";
  };

  // FIXED: Robust PDF Download Logic (Handles both SSE Base64 and API Fallback)
  const handleDownloadPDF = async () => {
    setDownloadError(null);
    setIsDownloading(true);

    try {
      // 1. If Base64 is provided via SSE, decode and download
      if (pdfBase64) {
        let base64String = pdfBase64;
        if (base64String.includes(",")) {
          base64String = base64String.split(",")[1];
        }

        const byteCharacters = atob(base64String);
        const byteNumbers = new Array(byteCharacters.length);
        for (let i = 0; i < byteCharacters.length; i++) {
          byteNumbers[i] = byteCharacters.charCodeAt(i);
        }
        const byteArray = new Uint8Array(byteNumbers);
        const blob = new Blob([byteArray], { type: "application/pdf" });
        
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `Orbit_AI_Report_${new Date().getTime()}.pdf`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        window.URL.revokeObjectURL(url);
        return; // Exit if successful
      }

      // 2. Fallback: If no Base64, call the backend API directly
      const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      const res = await fetch(`${backendUrl}/api/ai-trade-integration/report/download`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(result),
      });
      
      if (!res.ok) throw new Error("Failed to generate PDF report from server.");
      
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `Orbit_AI_Report_${new Date().getTime()}.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);

    } catch (error: any) {
      console.error("PDF Download Failed:", error);
      setDownloadError(`Error: ${error.message || "Could not generate PDF."}`);
    } finally {
      setIsDownloading(false);
    }
  };

  const renderExtractedValue = (value: any) => {
    if (value === null || value === undefined) return <span className="text-slate-400 italic">null</span>;
    if (typeof value === "object") return <span className="text-xs font-mono bg-slate-100 p-1 rounded">{JSON.stringify(value)}</span>;
    return String(value);
  };

  return (
    <div className="max-w-7xl mx-auto space-y-6 animate-in fade-in slide-in-from-bottom-4 duration-500">
      <div className="bg-white rounded-2xl shadow-sm border border-slate-200 overflow-hidden">
        
        {/* Header Section */}
        <div className={`p-6 sm:p-8 flex flex-col md:flex-row md:items-center justify-between gap-6 ${getHeroBg(overall)} text-white`}>
          <div className="flex items-center gap-5">
            <div className="p-4 bg-white/20 rounded-2xl backdrop-blur-sm">
              {(overall || "").toUpperCase() === "PASSED" ? (<ShieldCheck className="w-10 h-10 text-white" />) : (overall || "").toUpperCase() === "FAILED" ? (<XCircle className="w-10 h-10 text-white" />) : (<AlertTriangle className="w-10 h-10 text-white" />)}
            </div>
            <div>
              <p className="text-sm font-medium text-white/80 uppercase tracking-wider mb-1">Overall Status</p>
              <h1 className="text-3xl sm:text-4xl font-extrabold tracking-tight">{overall}</h1>
            </div>
          </div>
          <div className="flex flex-col sm:flex-row items-center gap-4">
            <div className="bg-white/10 backdrop-blur-md px-6 py-3 rounded-xl border border-white/20 text-center min-w-[150px]">
              <p className="text-xs font-medium text-white/80 uppercase tracking-wider mb-1">Risk Score</p>
              <div className="text-3xl font-bold">{result.risk_score ?? 0}<span className="text-lg text-white/60">/100</span></div>
            </div>
            <div className="flex gap-3 w-full sm:w-auto">
              {/* Button is now ALWAYS active and says Download PDF */}
              <button 
                onClick={handleDownloadPDF} 
                disabled={isDownloading} 
                className="flex-1 sm:flex-none flex items-center justify-center gap-2 px-5 py-3 bg-white text-slate-800 font-bold rounded-xl hover:bg-slate-50 transition-colors shadow-sm disabled:opacity-70 disabled:cursor-not-allowed"
              >
                {isDownloading ? <Loader2 className="w-5 h-5 animate-spin" /> : <Download className="w-5 h-5" />} 
                {isDownloading ? "Generating..." : "Download PDF"}
              </button>
              <button onClick={onReset} className="flex-1 sm:flex-none flex items-center justify-center gap-2 px-5 py-3 bg-black/20 hover:bg-black/30 text-white font-bold rounded-xl transition-colors shadow-sm">
                <RefreshCw className="w-5 h-5" /> New
              </button>
            </div>
          </div>
        </div>

        {/* Download Error Banner */}
        {downloadError && (
          <div className="bg-rose-50 border-b border-rose-200 p-3 px-6 flex items-center justify-between animate-in fade-in">
            <div className="flex items-center gap-2 text-rose-700 text-sm font-medium">
              <AlertCircle className="w-4 h-4" /> {downloadError}
            </div>
            <button onClick={() => setDownloadError(null)} className="text-rose-500 hover:text-rose-700 text-xs font-bold uppercase">Dismiss</button>
          </div>
        )}

        {/* Tabs */}
        <div className="flex border-b border-slate-200 overflow-x-auto bg-slate-50">
          <button onClick={() => setActiveTab("compliance")} className={`flex items-center gap-2 px-6 py-4 text-sm font-bold border-b-2 transition-colors whitespace-nowrap ${activeTab === "compliance" ? "border-sky-500 text-sky-600 bg-white" : "border-transparent text-slate-500 hover:text-slate-800 hover:bg-slate-100"}`}>
            <ShieldCheck className="w-4 h-4" /> Compliance & Risk
          </button>
          <button onClick={() => setActiveTab("cross_match")} className={`flex items-center gap-2 px-6 py-4 text-sm font-bold border-b-2 transition-colors whitespace-nowrap ${activeTab === "cross_match" ? "border-sky-500 text-sky-600 bg-white" : "border-transparent text-slate-500 hover:text-slate-800 hover:bg-slate-100"}`}>
            <Activity className="w-4 h-4" /> Cross-Match Matrix
          </button>
          <button onClick={() => setActiveTab("extracted")} className={`flex items-center gap-2 px-6 py-4 text-sm font-bold border-b-2 transition-colors whitespace-nowrap ${activeTab === "extracted" ? "border-sky-500 text-sky-600 bg-white" : "border-transparent text-slate-500 hover:text-slate-800 hover:bg-slate-100"}`}>
            <FileText className="w-4 h-4" /> Extracted Data
          </button>
        </div>

        {/* Content */}
        <div className="p-6 bg-white min-h-[400px]">
          
          {activeTab === "compliance" && (
            <div className="space-y-4">
              {result.compliance && result.compliance.length > 0 ? (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {result.compliance.map((check: any, idx: number) => (
                    <div key={idx} className={`p-5 rounded-xl border ${getStatusColor(check.status)} flex items-start gap-4 transition-all hover:shadow-md`}>
                      <div className="mt-0.5">{getStatusIcon(check.status)}</div>
                      <div>
                        <div className="flex items-center gap-2 mb-1">
                          <h3 className="font-bold text-slate-800">{check.name}</h3>
                          <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-white/50 border border-current opacity-80 uppercase tracking-wider">{check.status}</span>
                        </div>
                        <p className="text-sm text-slate-600 leading-relaxed">{check.message}</p>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="flex flex-col items-center justify-center py-16 text-slate-400">
                  <Search className="w-12 h-12 mb-3 opacity-20" />
                  <p className="text-sm font-medium">No compliance checks found in the response.</p>
                </div>
              )}
            </div>
          )}

          {activeTab === "cross_match" && (
            <div className="space-y-6">
              <div className="grid grid-cols-3 gap-4">
                <div className="bg-emerald-50 border border-emerald-200 p-4 rounded-xl text-center">
                  <p className="text-xs font-bold text-emerald-600 uppercase tracking-wider mb-1">Passed</p>
                  <p className="text-2xl font-black text-emerald-700">{result.cross_match?.executive_summary?.passed ?? 0}</p>
                </div>
                <div className="bg-amber-50 border border-amber-200 p-4 rounded-xl text-center">
                  <p className="text-xs font-bold text-amber-600 uppercase tracking-wider mb-1">Warnings</p>
                  <p className="text-2xl font-black text-amber-700">{result.cross_match?.executive_summary?.warnings ?? 0}</p>
                </div>
                <div className="bg-rose-50 border border-rose-200 p-4 rounded-xl text-center">
                  <p className="text-xs font-bold text-rose-600 uppercase tracking-wider mb-1">Failures</p>
                  <p className="text-2xl font-black text-rose-700">{result.cross_match?.executive_summary?.failures ?? 0}</p>
                </div>
              </div>
              {result.cross_match?.checks && result.cross_match.checks.length > 0 ? (
                <div className="border border-slate-200 rounded-xl overflow-hidden shadow-sm">
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-sm">
                      <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                        <tr><th className="px-6 py-4 font-bold">Rule ID</th><th className="px-6 py-4 font-bold">Status</th><th className="px-6 py-4 font-bold">Message</th></tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 bg-white">
                        {result.cross_match.checks.map((check: any, idx: number) => (
                          <tr key={idx} className="hover:bg-slate-50/50 transition-colors">
                            <td className="px-6 py-4 font-mono text-xs font-semibold text-slate-700">{check.rule_id}</td>
                            <td className="px-6 py-4"><span className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold border ${getStatusColor(check.status)}`}>{getStatusIcon(check.status)}{check.status}</span></td>
                            <td className="px-6 py-4 text-slate-600">{check.message}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : (
                <div className="flex flex-col items-center justify-center py-12 text-slate-400 border border-dashed rounded-xl">
                  <Activity className="w-12 h-12 mb-3 opacity-20" />
                  <p className="text-sm font-medium">No cross-match rules were executed.</p>
                </div>
              )}
            </div>
          )}

          {activeTab === "extracted" && (
            <div>
              {result.extracted && Object.keys(result.extracted).length > 0 ? (
                <div className="border border-slate-200 rounded-xl overflow-hidden shadow-sm">
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-sm">
                      <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                        <tr><th className="px-6 py-4 font-bold w-1/3">Field Name</th><th className="px-6 py-4 font-bold">Extracted Value</th></tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 bg-white">
                        {Object.entries(result.extracted).map(([key, value], idx) => (
                          <tr key={idx} className="hover:bg-slate-50/50 transition-colors">
                            <td className="px-6 py-3 font-medium text-slate-700 capitalize">{key.replace(/_/g, " ")}</td>
                            <td className="px-6 py-3 text-slate-600 break-words max-w-md">{renderExtractedValue(value)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : (
                <div className="flex flex-col items-center justify-center py-20 text-slate-400 border-2 border-dashed border-slate-200 rounded-2xl bg-slate-50">
                  <Database className="w-16 h-16 mb-4 opacity-20" />
                  <h3 className="text-lg font-bold text-slate-600 mb-1">No Data Extracted</h3>
                  <p className="text-sm">The backend did not return any extracted fields for these documents.</p>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
