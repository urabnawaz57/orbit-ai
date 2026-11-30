"use client";

import React, { useState, useEffect, useRef, ChangeEvent, DragEvent } from "react";
import { UploadCloud, FileText, X, CheckCircle2, AlertCircle, Loader2, FileBox, Package } from "lucide-react";
import { createBrowserClient } from "@supabase/ssr";
import CombinedAnalysisPanel from "@/components/CombinedAnalysisPanel";

type FileType = "invoice" | "pl" | "bl";
type Status = "idle" | "uploading" | "success" | "error";

export default function AIDocsPage() {
  const [files, setFiles] = useState<any>({ invoice: null, pl: null, bl: null });
  const [country, setCountry] = useState<string>("GCC");
  const [status, setStatus] = useState<Status>("idle");
  const [progress, setProgress] = useState<number>(0);
  const [errorMessage, setErrorMessage] = useState<string>("");
  const [resultData, setResultData] = useState<any>(null);
  const [pdfBase64, setPdfBase64] = useState<string | null>(null);

  useEffect(() => {
    const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
    fetch(backendUrl, { method: "HEAD" }).catch(() => console.log("Pinging backend..."));
  }, []);

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>, type: FileType) => {
    if (e.target.files && e.target.files[0]) {
      setFiles((prev: any) => ({ ...prev, [type]: e.target.files![0] }));
      setErrorMessage("");
      if (status === "error") setStatus("idle");
    }
  };

  const handleAnalyze = async () => {
    if (!files.invoice || !files.pl || !files.bl) return;
    setStatus("uploading"); setProgress(10); setErrorMessage("");

    const supabase = createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
    const { data: { session } } = await supabase.auth.getSession();
    
    // ---> YAHAN CHANGE KIYA GAYA HAI (Frontend block removed) <---
    const token = session?.access_token;

    const formData = new FormData();
    formData.append("invoice", files.invoice);
    formData.append("packing_list", files.pl);
    formData.append("bill_of_lading", files.bl);
    formData.append("destination_country", country);

    try {
      const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      
      const headers: any = {};
      if (token) {
        headers["Authorization"] = `Bearer ${token}`;
      }

      const res = await fetch(`${backendUrl}/api/ai-trade-integration/pipeline/stream`, {
        method: "POST",
        headers: headers,
        body: formData,
      });

      if (!res.ok) throw new Error(`Server Error: ${res.status} - ${res.statusText}`);

      const reader = res.body?.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (reader) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";
        
        for (const line of lines) {
          if (line.startsWith("data: ")) {
            const dataStr = line.slice(6);
            if (dataStr === "[DONE]") continue;
            try {
              const parsed = JSON.parse(dataStr);
              if (parsed.error) throw new Error(parsed.error);
              if (parsed.progress) setProgress(parsed.progress);
              if (parsed.status === "done" && parsed.result) {
                 setResultData(parsed.result);
                 setPdfBase64(parsed.FINAL_PDF_BASE64 || null);
                 setStatus("success");
                 return;
              }
            } catch (e) {}
          }
        }
      }
      throw new Error("Stream ended without result.");
    } catch (err: any) {
      setErrorMessage(err.message || "Failed to connect to server.");
      setStatus("error");
    }
  };

  const handleReset = () => {
    setFiles({ invoice: null, pl: null, bl: null });
    setResultData(null); setPdfBase64(null); setStatus("idle"); setProgress(0); setErrorMessage("");
  };

  if (status === "success" && resultData) {
    return <div className="p-4 sm:p-6 lg:p-8 max-w-7xl mx-auto"><CombinedAnalysisPanel result={resultData} pdfBase64={pdfBase64} onReset={handleReset} /></div>;
  }

  return (
    <div className="min-h-screen bg-slate-50 py-12 px-4 sm:px-6 lg:px-8">
      <div className="max-w-5xl mx-auto">
        <div className="mb-8 text-center sm:text-left">
          <h1 className="text-3xl font-extrabold text-slate-900 tracking-tight">AI Document Analysis</h1>
          <p className="mt-2 text-slate-500 text-sm sm:text-base">Upload trade documents for AI extraction and cross-matching.</p>
        </div>

        <div className="bg-white rounded-2xl shadow-sm border border-slate-200 overflow-hidden">
          <div className="p-6 sm:p-8">
            <div className="mb-8 max-w-sm">
              <label className="block text-sm font-semibold text-slate-700 mb-2">Destination Country</label>
              <select value={country} onChange={(e) => setCountry(e.target.value)} disabled={status === "uploading"} className="w-full px-4 py-3 border border-slate-300 rounded-xl text-sm bg-slate-50 focus:bg-white focus:ring-2 focus:ring-sky-500 outline-none transition-all">
                <option value="US">United States (CBP)</option>
                <option value="EU">European Union (UCC)</option>
                <option value="UK">United Kingdom (CDS)</option>
                <option value="GCC">GCC (Middle East)</option>
              </select>
            </div>

            {status === "error" && (
              <div className="mb-6 p-4 bg-rose-50 border border-rose-200 rounded-xl flex items-start gap-3 animate-in fade-in">
                <AlertCircle className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
                <div><h4 className="text-sm font-bold text-rose-800">Error: {errorMessage}</h4></div>
              </div>
            )}

            <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
              {[
                { type: "invoice", title: "Commercial Invoice", icon: FileText },
                { type: "pl", title: "Packing List", icon: Package },
                { type: "bl", title: "Bill of Lading", icon: FileBox }
              ].map(({ type, title, icon: Icon }) => (
                <div key={type} className={`relative flex flex-col items-center justify-center p-8 rounded-xl border-2 border-dashed transition-all duration-200 ${files[type] ? "border-emerald-300 bg-emerald-50/30" : "border-slate-300 bg-white hover:bg-slate-50"}`}>
                  <input type="file" onChange={(e) => handleFileChange(e, type as FileType)} className="absolute inset-0 w-full h-full opacity-0 cursor-pointer z-10" disabled={status === "uploading"} />
                  {!files[type] ? (
                    <>
                      <div className="p-4 rounded-full mb-4 bg-slate-100 text-slate-500"><Icon size={32} /></div>
                      <h3 className="text-sm font-bold text-slate-700 mb-1">{title}</h3>
                      <p className="text-xs text-slate-500 text-center">Click or drag file here</p>
                    </>
                  ) : (
                    <div className="w-full flex flex-col items-center z-20 pointer-events-none">
                      <div className="p-4 rounded-full mb-4 bg-emerald-100 text-emerald-600"><CheckCircle2 size={32} /></div>
                      <h3 className="text-sm font-bold text-slate-800 text-center mb-1 truncate w-full px-4">{files[type].name}</h3>
                      <p className="text-xs text-emerald-600 font-medium">Ready for analysis</p>
                    </div>
                  )}
                </div>
              ))}
            </div>

            {status === "uploading" && (
              <div className="mb-8 p-4 bg-slate-50 border border-slate-200 rounded-xl">
                <div className="flex justify-between items-center mb-2">
                  <span className="text-sm font-semibold text-sky-700 flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" /> Processing...</span>
                  <span className="text-sm font-bold text-sky-700">{progress}%</span>
                </div>
                <div className="w-full bg-slate-200 rounded-full h-2 overflow-hidden"><div className="bg-sky-600 h-2 rounded-full transition-all duration-300" style={{ width: `${progress}%` }}></div></div>
              </div>
            )}

            <div className="flex items-center gap-4 pt-4 border-t border-slate-100">
              <button onClick={handleAnalyze} disabled={!files.invoice || !files.pl || !files.bl || status === "uploading"} className={`px-8 py-3.5 rounded-xl font-bold text-sm shadow-sm transition-all flex items-center justify-center gap-2 ${!files.invoice || !files.pl || !files.bl || status === "uploading" ? "bg-slate-300 text-slate-500 cursor-not-allowed" : "bg-sky-600 hover:bg-sky-700 text-white"}`}>
                {status === "uploading" ? "Processing..." : "Analyze Documents"}
              </button>
              <button onClick={handleReset} className="px-4 py-3.5 text-slate-500 hover:text-slate-800 text-sm font-semibold">Clear All</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
