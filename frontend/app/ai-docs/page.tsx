"use client";

import React, { useState, useEffect, useRef, ChangeEvent, DragEvent } from "react";
import { UploadCloud, FileText, X, CheckCircle2, AlertCircle, Loader2, FileBox, Package } from "lucide-react";
import { createBrowserClient } from "@supabase/ssr";
import CombinedAnalysisPanel from "@/components/CombinedAnalysisPanel";

type FileType = "invoice" | "pl" | "bl";
type Status = "idle" | "uploading" | "success" | "error";

interface FileState {
  invoice: File | null;
  pl: File | null;
  bl: File | null;
}

interface FileUploadBoxProps {
  type: FileType;
  title: string;
  icon: React.ElementType;
  isActive: boolean;
  file: File | null;
  status: Status;
  onDragOver: (e: DragEvent<HTMLDivElement>, type: FileType) => void;
  onDragLeave: (e: DragEvent<HTMLDivElement>) => void;
  onDrop: (e: DragEvent<HTMLDivElement>, type: FileType) => void;
  onFileChange: (e: ChangeEvent<HTMLInputElement>, type: FileType) => void;
  onRemove: (type: FileType) => void;
}

const FileUploadBox: React.FC<FileUploadBoxProps> = ({
  type, title, icon: Icon, isActive, file, status,
  onDragOver, onDragLeave, onDrop, onFileChange, onRemove,
}) => {
  return (
    <div
      onDragOver={(e) => onDragOver(e, type)}
      onDragLeave={onDragLeave}
      onDrop={(e) => onDrop(e, type)}
      className={`relative flex flex-col items-center justify-center p-8 rounded-xl border-2 border-dashed transition-all duration-200 ${
        isActive ? "border-sky-500 bg-sky-50" : file ? "border-emerald-300 bg-emerald-50/30" : "border-slate-300 bg-white hover:bg-slate-50 hover:border-sky-400"
      }`}
    >
      <input type="file" accept=".pdf,.jpg,.jpeg,.png" onChange={(e) => onFileChange(e, type)} className="absolute inset-0 w-full h-full opacity-0 cursor-pointer z-10" disabled={status === "uploading"} title="" />
      {!file ? (
        <>
          <div className={`p-4 rounded-full mb-4 transition-colors ${isActive ? "bg-sky-100 text-sky-600" : "bg-slate-100 text-slate-500"}`}><Icon size={32} /></div>
          <h3 className="text-sm font-bold text-slate-700 text-center mb-1">{title}</h3>
          <p className="text-xs text-slate-500 text-center">Click or drag file here</p>
          <p className="text-[10px] text-slate-400 mt-2 text-center uppercase tracking-wider">PDF, JPG, PNG (Max 10MB)</p>
        </>
      ) : (
        <div className="w-full flex flex-col items-center z-20 pointer-events-none">
          <div className="p-4 rounded-full mb-4 bg-emerald-100 text-emerald-600"><CheckCircle2 size={32} /></div>
          <h3 className="text-sm font-bold text-slate-800 text-center mb-1 truncate w-full px-4">{file.name}</h3>
          <p className="text-xs text-emerald-600 font-medium">Ready for analysis</p>
          <button onClick={(e) => { e.preventDefault(); e.stopPropagation(); onRemove(type); }} className="mt-4 px-4 py-1.5 text-xs font-semibold text-rose-600 bg-rose-50 hover:bg-rose-100 rounded-full transition-colors flex items-center gap-1 pointer-events-auto"><X size={14} /> Remove</button>
        </div>
      )}
    </div>
  );
};

export default function AIDocsPage() {
  const [files, setFiles] = useState<FileState>({ invoice: null, pl: null, bl: null });
  const [country, setCountry] = useState<string>("GCC");
  const [status, setStatus] = useState<Status>("idle");
  const [progress, setProgress] = useState<number>(0);
  const [errorMessage, setErrorMessage] = useState<string>("");
  const [resultData, setResultData] = useState<any>(null);
  const [pdfBase64, setPdfBase64] = useState<string | null>(null);
  const [dragActive, setDragActive] = useState<FileType | null>(null);

  const abortControllerRef = useRef<AbortController | null>(null);

  // ---> PING SERVER ON LOAD (SOLVES RENDER COLD START) <---
  useEffect(() => {
    const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
    fetch(backendUrl, { method: "HEAD" }).catch(() => {
      console.log("Pinging backend to wake up...");
    });
    
    return () => { if (abortControllerRef.current) abortControllerRef.current.abort(); };
  }, []);

  const validateFile = (file: File): boolean => {
    const allowedTypes = ["application/pdf", "image/jpeg", "image/png"];
    if (!allowedTypes.includes(file.type)) { setErrorMessage(`Invalid file type: ${file.name}.`); setStatus("error"); return false; }
    if (file.size > 10 * 1024 * 1024) { setErrorMessage(`File too large: ${file.name}. Maximum 10MB.`); setStatus("error"); return false; }
    return true;
  };

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>, type: FileType) => {
    setErrorMessage("");
    if (e.target.files && e.target.files.length > 0) {
      const file = e.target.files[0];
      if (validateFile(file)) { setFiles((prev) => ({ ...prev, [type]: file })); if (status === "error") setStatus("idle"); }
    }
  };

  const handleDragOver = (e: DragEvent<HTMLDivElement>, type: FileType) => { e.preventDefault(); e.stopPropagation(); setDragActive(type); };
  const handleDragLeave = (e: DragEvent<HTMLDivElement>) => { e.preventDefault(); e.stopPropagation(); setDragActive(null); };
  const handleDrop = (e: DragEvent<HTMLDivElement>, type: FileType) => {
    e.preventDefault(); e.stopPropagation(); setDragActive(null); setErrorMessage("");
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      const file = e.dataTransfer.files[0];
      if (validateFile(file)) { setFiles((prev) => ({ ...prev, [type]: file })); if (status === "error") setStatus("idle"); }
    }
  };

  const removeFile = (type: FileType) => { setFiles((prev) => ({ ...prev, [type]: null })); if (status === "error") setStatus("idle"); };

  const getLoadingText = (prog: number) => {
    if (prog < 20) return "Uploading secure documents...";
    if (prog < 50) return "Running OCR Extraction...";
    if (prog < 80) return "Checking 20 Deterministic Rules...";
    return "Generating tamper-proof PDF...";
  };

  const handleReset = () => {
    setFiles({ invoice: null, pl: null, bl: null });
    setResultData(null); setPdfBase64(null); setStatus("idle"); setProgress(0); setErrorMessage("");
  };

  const handleAnalyze = async () => {
    if (!files.invoice || !files.pl || !files.bl) return;
    setStatus("uploading"); setProgress(0); setErrorMessage(""); setResultData(null); setPdfBase64(null);

    // ---> GET SUPABASE JWT TOKEN <---
    const supabase = createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
    const { data: { session } } = await supabase.auth.getSession();
    const token = session?.access_token;

    if (!token) {
       setErrorMessage("You are not logged in. Please refresh the page.");
       setStatus("error");
       return;
    }

    const formData = new FormData();
    formData.append("invoice", files.invoice);
    formData.append("packing_list", files.pl);
    formData.append("bill_of_lading", files.bl);
    formData.append("destination_country", country);

    abortControllerRef.current = new AbortController();

    try {
      const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      const res = await fetch(`${backendUrl}/api/ai-trade-integration/pipeline/stream`, {
        method: "POST", 
        headers: {
          "Authorization": `Bearer ${token}` // SENDING TOKEN TO BACKEND
        },
        body: formData, 
        signal: abortControllerRef.current.signal,
      });

      if (!res.ok) {
        let errDetail = `HTTP Error ${res.status}: ${res.statusText}`;
        try { const errJson = await res.json(); if (errJson.detail) errDetail = errJson.detail; } catch (e) {}
        throw new Error(errDetail);
      }

      if (!res.body) throw new Error("No response body received from server.");

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let finalResult = null;
      let finalPdf = null;

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";
        
        for (const line of lines) {
          const trimmedLine = line.trim();
          if (trimmedLine.startsWith("data: ")) {
            const dataStr = trimmedLine.slice(6);
            if (dataStr === "[DONE]") continue;
            try {
              const parsed = JSON.parse(dataStr);
              if (parsed.error) { setErrorMessage(parsed.error); setStatus("error"); return; }
              if (parsed.progress !== undefined) setProgress(parsed.progress);
              if (parsed.result) finalResult = parsed.result;
              if (parsed.FINAL_PDF_BASE64) finalPdf = parsed.FINAL_PDF_BASE64;
            } catch (e) { console.error("SSE Parse Error:", e); }
          }
        }
      }

      if (finalResult) {
        setProgress(100); setResultData(finalResult); 
        if (finalPdf) setPdfBase64(finalPdf);
        setStatus("success");
      } else {
        throw new Error("Analysis completed but no result data was returned.");
      }

    } catch (err: any) {
      if (err.name === "AbortError") return;
      if (err.message.includes("Failed to fetch")) {
         setErrorMessage("Server is taking longer than usual to respond. Please wait 30 seconds and click Analyze again.");
      } else {
         setErrorMessage(err.message || "An unexpected network error occurred.");
      }
      setStatus("error");
    }
  };

  if (status === "success" && resultData) {
    return (
      <div className="p-4 sm:p-6 lg:p-8 max-w-7xl mx-auto">
        <CombinedAnalysisPanel result={resultData} pdfBase64={pdfBase64} onReset={handleReset} />
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 py-12 px-4 sm:px-6 lg:px-8">
      <div className="max-w-5xl mx-auto">
        <div className="mb-8 text-center sm:text-left">
          <h1 className="text-3xl font-extrabold text-slate-900 tracking-tight">AI Docs + Compliance</h1>
          <p className="mt-2 text-slate-500 text-sm sm:text-base">Upload trade documents - AI extraction + compliance screening</p>
        </div>

        <div className="bg-white rounded-2xl shadow-sm border border-slate-200 overflow-hidden">
          <div className="p-6 sm:p-8">
            <div className="mb-8 max-w-sm">
              <label className="block text-sm font-semibold text-slate-700 mb-2">Destination Country (Customs Rules)</label>
              <select value={country} onChange={(e) => setCountry(e.target.value)} disabled={status === "uploading"} className="w-full px-4 py-3 border border-slate-300 rounded-xl text-sm bg-slate-50 focus:bg-white focus:ring-2 focus:ring-sky-500 outline-none transition-all">
                <option value="US">United States (CBP)</option>
                <option value="EU">European Union (UCC)</option>
                <option value="UK">United Kingdom (CDS)</option>
                <option value="GCC">GCC (Middle East)</option>
              </select>
              <p className="text-xs text-slate-500 mt-2">The system will apply mandatory fields based on this selection.</p>
            </div>

            {status === "error" && (
              <div className="mb-6 p-4 bg-rose-50 border border-rose-200 rounded-xl flex items-start gap-3 animate-in fade-in">
                <AlertCircle className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
                <div><h4 className="text-sm font-bold text-rose-800">Error: {errorMessage}</h4></div>
              </div>
            )}

            <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
              <FileUploadBox type="invoice" title="Commercial Invoice" icon={FileText} isActive={dragActive === "invoice"} file={files.invoice} status={status} onDragOver={handleDragOver} onDragLeave={handleDragLeave} onDrop={handleDrop} onFileChange={handleFileChange} onRemove={removeFile} />
              <FileUploadBox type="pl" title="Packing List" icon={Package} isActive={dragActive === "pl"} file={files.pl} status={status} onDragOver={handleDragOver} onDragLeave={handleDragLeave} onDrop={handleDrop} onFileChange={handleFileChange} onRemove={removeFile} />
              <FileUploadBox type="bl" title="Bill of Lading" icon={FileBox} isActive={dragActive === "bl"} file={files.bl} status={status} onDragOver={handleDragOver} onDragLeave={handleDragLeave} onDrop={handleDrop} onFileChange={handleFileChange} onRemove={removeFile} />
            </div>

            <div className="bg-slate-50 rounded-xl p-4 border border-slate-200 mb-8">
              <h4 className="text-sm font-bold text-slate-800 mb-2">What happens next:</h4>
              <ul className="text-xs text-slate-600 space-y-1.5 ml-4 list-disc marker:text-sky-500">
                <li>Extracts 40+ fields per document (12 languages)</li>
                <li>Cross-validates amounts, parties, dates (UCP 600)</li>
                <li>Screens against sanctions, AML, dual-use, high-risk countries</li>
              </ul>
            </div>

            {status === "uploading" && (
              <div className="mb-8 p-4 bg-slate-50 border border-slate-200 rounded-xl">
                <div className="flex justify-between items-center mb-2">
                  <span className="text-sm font-semibold text-sky-700 flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" /> {getLoadingText(progress)}</span>
                  <span className="text-sm font-bold text-sky-700">{progress}%</span>
                </div>
                <div className="w-full bg-slate-200 rounded-full h-2 overflow-hidden"><div className="bg-sky-600 h-2 rounded-full transition-all duration-300" style={{ width: `${progress}%` }}></div></div>
              </div>
            )}

            <div className="flex items-center gap-4 pt-4 border-t border-slate-100">
              <button onClick={handleAnalyze} disabled={!files.invoice || !files.pl || !files.bl || status === "uploading"} className={`px-8 py-3.5 rounded-xl font-bold text-sm shadow-sm transition-all flex items-center justify-center gap-2 ${!files.invoice || !files.pl || !files.bl || status === "uploading" ? "bg-slate-300 text-slate-500 cursor-not-allowed" : "bg-sky-600 hover:bg-sky-700 text-white"}`}>
                {status === "uploading" ? (<><Loader2 className="w-5 h-5 animate-spin" />Processing...</>) : (<><UploadCloud className="w-5 h-5" />Analyze Documents</>)}
              </button>
              <button onClick={handleReset} className="px-4 py-3.5 text-slate-500 hover:text-slate-800 text-sm font-semibold transition-colors">Clear All</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
