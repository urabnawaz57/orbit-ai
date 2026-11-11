"use client";

import React, { useState, useEffect, useRef, ChangeEvent, DragEvent } from "react";
import { UploadCloud, FileText, X, CheckCircle2, AlertCircle, Loader2, FileBox, Package, ShieldAlert } from "lucide-react";
import Link from "next/link";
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
      <input
        type="file"
        accept=".pdf,.jpg,.jpeg,.png"
        onChange={(e) => onFileChange(e, type)}
        className="absolute inset-0 w-full h-full opacity-0 cursor-pointer z-10"
        disabled={status === "uploading"}
        title=""
      />
      {!file ? (
        <>
          <div className={`p-4 rounded-full mb-4 transition-colors ${isActive ? "bg-sky-100 text-sky-600" : "bg-slate-100 text-slate-500"}`}>
            <Icon size={32} />
          </div>
          <h3 className="text-sm font-bold text-slate-700 text-center mb-1">{title}</h3>
          <p className="text-xs text-slate-500 text-center">Click or drag file here</p>
          <p className="text-[10px] text-slate-400 mt-2 text-center uppercase tracking-wider">PDF, JPG, PNG (Max 10MB)</p>
        </>
      ) : (
        <div className="w-full flex flex-col items-center z-20 pointer-events-none">
          <div className="p-4 rounded-full mb-4 bg-emerald-100 text-emerald-600">
            <CheckCircle2 size={32} />
          </div>
          <h3 className="text-sm font-bold text-slate-800 text-center mb-1 truncate w-full px-4">{file.name}</h3>
          <p className="text-xs text-emerald-600 font-medium">Ready for analysis</p>
          <button
            onClick={(e) => { e.preventDefault(); e.stopPropagation(); onRemove(type); }}
            className="mt-4 px-4 py-1.5 text-xs font-semibold text-rose-600 bg-rose-50 hover:bg-rose-100 rounded-full transition-colors flex items-center gap-1 pointer-events-auto"
          >
            <X size={14} /> Remove
          </button>
        </div>
      )}
    </div>
  );
};

export default function AIDocsPage() {
  const [files, setFiles] = useState<FileState>({ invoice: null, pl: null, bl: null });
  const [country, setCountry] = useState<string>("US");
  const [status, setStatus] = useState<Status>("idle");
  const [progress, setProgress] = useState<number>(0);
  const [errorMessage, setErrorMessage] = useState<string>("");
  const [resultData, setResultData] = useState<any>(null);
  const [pdfBase64, setPdfBase64] = useState<string | null>(null);
  const [dragActive, setDragActive] = useState<FileType | null>(null);

  // SaaS Logic States
  const [showUpgradeModal, setShowUpgradeModal] = useState(false);
  const [currentScans, setCurrentScans] = useState(0);
  const [scansLimit, setScansLimit] = useState(10);

  const abortControllerRef = useRef<AbortController | null>(null);

  // Load Limits on Mount
  useEffect(() => {
    const planLimits: Record<string, number> = { free: 10, basic: 100, pro: 300, business: 1000, annual_pro: 3600 };
    const savedPlan = localStorage.getItem("orbit_plan") || "free";
    const savedScans = parseInt(localStorage.getItem("orbit_scans") || "0", 10);
    const savedDate = localStorage.getItem("orbit_cycle_end");

    // Reset logic on load
    const now = new Date();
    if (savedDate && new Date(savedDate) < now) {
       localStorage.setItem("orbit_scans", "0");
       setCurrentScans(0);
    } else {
       setCurrentScans(savedScans);
    }

    setScansLimit(planLimits[savedPlan] || 10);

    return () => {
      if (abortControllerRef.current) abortControllerRef.current.abort();
    };
  }, []);

  const validateFile = (file: File): boolean => {
    const allowedTypes = ["application/pdf", "image/jpeg", "image/png"];
    if (!allowedTypes.includes(file.type)) {
      setErrorMessage(`Invalid file type: ${file.name}. Only PDF, JPG, JPEG, and PNG are allowed.`);
      setStatus("error");
      return false;
    }
    if (file.size > 10 * 1024 * 1024) {
      setErrorMessage(`File too large: ${file.name}. Maximum size is 10MB.`);
      setStatus("error");
      return false;
    }
    return true;
  };

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>, type: FileType) => {
    setErrorMessage("");
    if (e.target.files && e.target.files.length > 0) {
      const file = e.target.files[0];
      if (validateFile(file)) {
        setFiles((prev) => ({ ...prev, [type]: file }));
        if (status === "error") setStatus("idle");
      }
    }
  };

  const handleDragOver = (e: DragEvent<HTMLDivElement>, type: FileType) => {
    e.preventDefault(); e.stopPropagation(); setDragActive(type);
  };

  const handleDragLeave = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault(); e.stopPropagation(); setDragActive(null);
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>, type: FileType) => {
    e.preventDefault(); e.stopPropagation(); setDragActive(null); setErrorMessage("");
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      const file = e.dataTransfer.files[0];
      if (validateFile(file)) {
        setFiles((prev) => ({ ...prev, [type]: file }));
        if (status === "error") setStatus("idle");
      }
    }
  };

  const removeFile = (type: FileType) => {
    setFiles((prev) => ({ ...prev, [type]: null }));
    if (status === "error") setStatus("idle");
  };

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

    // CRITICAL SAAS LOGIC: Check Limit BEFORE Upload
    if (currentScans >= scansLimit) {
      setShowUpgradeModal(true);
      return; 
    }

    setStatus("uploading"); setProgress(0); setErrorMessage(""); setResultData(null); setPdfBase64(null);

    const formData = new FormData();
    formData.append("invoice", files.invoice);
    formData.append("packing_list", files.pl);
    formData.append("bill_of_lading", files.bl);
    formData.append("destination_country", country);

    abortControllerRef.current = new AbortController();

    try {
      const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      const res = await fetch(`${backendUrl}/api/ai-trade-integration/pipeline/stream`, {
        method: "POST", body: formData, signal: abortControllerRef.current.signal,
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
            } catch (e) { console.error("SSE JSON Parse Error:", e); }
          }
        }
      }

      if (finalResult) {
        // Success: Increment scan counter
        const newCount = currentScans + 1;
        setCurrentScans(newCount);
        localStorage.setItem("orbit_scans", newCount.toString());

        setProgress(100); setResultData(finalResult); 
        if (finalPdf) setPdfBase64(finalPdf);
        setStatus("success");
      } else {
        throw new Error("Analysis completed but no result data was returned.");
      }

    } catch (err: any) {
      if (err.name === "AbortError") return;
      setErrorMessage(err.message || "An unexpected network error occurred.");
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
        <div className="mb-8 flex flex-col sm:flex-row sm:items-end justify-between gap-4">
          <div>
            <h1 className="text-3xl font-extrabold text-slate-900 tracking-tight">AI Document Analysis</h1>
            <p className="mt-2 text-slate-500 text-sm sm:text-base">Upload Commercial Invoice, Packing List, and Bill of Lading for strict UCP 600 compliance screening.</p>
          </div>
          {/* Show current usage to user */}
          <div className="bg-white px-4 py-2 border border-slate-200 rounded-xl text-sm font-semibold text-slate-600 shadow-sm shrink-0">
            Scans Used: <span className="text-sky-600">{currentScans}</span> / {scansLimit}
          </div>
        </div>

        <div className="bg-white rounded-2xl shadow-sm border border-slate-200 overflow-hidden">
          <div className="p-6 sm:p-8">
            <div className="mb-8 max-w-sm">
              <label className="block text-sm font-semibold text-slate-700 mb-2">Destination Country (Customs Rules)</label>
              <select value={country} onChange={(e) => setCountry(e.target.value)} disabled={status === "uploading"} className="w-full px-4 py-3 border border-slate-300 rounded-xl text-sm bg-slate-50 focus:bg-white focus:ring-2 focus:ring-sky-500 focus:border-sky-500 outline-none transition-all">
                <option value="US">United States (CBP)</option>
                <option value="EU">European Union (UCC)</option>
                <option value="UK">United Kingdom (CDS)</option>
                <option value="GCC">GCC (Middle East)</option>
                <option value="PK">Pakistan (WeBOC)</option>
                <option value="CN">China (GACC)</option>
              </select>
            </div>

            {status === "error" && (
              <div className="mb-6 p-4 bg-rose-50 border border-rose-200 rounded-xl flex items-start gap-3 animate-in fade-in slide-in-from-top-2">
                <AlertCircle className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
                <div>
                  <h4 className="text-sm font-bold text-rose-800">Analysis Failed</h4>
                  <p className="text-sm text-rose-600 mt-1">{errorMessage}</p>
                </div>
              </div>
            )}

            <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
              <FileUploadBox type="invoice" title="Commercial Invoice" icon={FileText} isActive={dragActive === "invoice"} file={files.invoice} status={status} onDragOver={handleDragOver} onDragLeave={handleDragLeave} onDrop={handleDrop} onFileChange={handleFileChange} onRemove={removeFile} />
              <FileUploadBox type="pl" title="Packing List" icon={Package} isActive={dragActive === "pl"} file={files.pl} status={status} onDragOver={handleDragOver} onDragLeave={handleDragLeave} onDrop={handleDrop} onFileChange={handleFileChange} onRemove={removeFile} />
              <FileUploadBox type="bl" title="Bill of Lading" icon={FileBox} isActive={dragActive === "bl"} file={files.bl} status={status} onDragOver={handleDragOver} onDragLeave={handleDragLeave} onDrop={handleDrop} onFileChange={handleFileChange} onRemove={removeFile} />
            </div>

            {status === "uploading" && (
              <div className="mb-8 p-6 bg-slate-50 border border-slate-200 rounded-xl">
                <div className="flex justify-between items-center mb-2">
                  <span className="text-sm font-semibold text-sky-700 flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" /> {getLoadingText(progress)}</span>
                  <span className="text-sm font-bold text-sky-700">{progress}%</span>
                </div>
                <div className="w-full bg-slate-200 rounded-full h-2.5 overflow-hidden"><div className="bg-sky-600 h-2.5 rounded-full transition-all duration-300 ease-out" style={{ width: `${progress}%` }}></div></div>
              </div>
            )}

            <div className="flex items-center justify-between pt-4 border-t border-slate-100">
              <p className="text-xs text-slate-500 max-w-md hidden sm:block">By clicking Analyze, you agree that documents are processed strictly via secure compliance rules.</p>
              <button onClick={handleAnalyze} disabled={!files.invoice || !files.pl || !files.bl || status === "uploading"} className={`w-full sm:w-auto px-8 py-3.5 rounded-xl font-bold text-sm shadow-sm transition-all flex items-center justify-center gap-2 ${!files.invoice || !files.pl || !files.bl || status === "uploading" ? "bg-slate-300 text-slate-500 cursor-not-allowed" : "bg-sky-600 hover:bg-sky-700 text-white hover:shadow-md"}`}>
                {status === "uploading" ? (<><Loader2 className="w-5 h-5 animate-spin" />Processing...</>) : (<><UploadCloud className="w-5 h-5" />Analyze Documents</>)}
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* ---> UPGRADE MODAL (Shows when limit reached) <--- */}
      {showUpgradeModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm animate-in fade-in">
          <div className="bg-white rounded-2xl shadow-xl w-full max-w-md overflow-hidden animate-in zoom-in-95">
            <div className="p-6 text-center">
              <div className="mx-auto w-16 h-16 rounded-full bg-rose-100 text-rose-600 flex items-center justify-center mb-4">
                <ShieldAlert className="w-8 h-8" />
              </div>
              <h3 className="text-xl font-bold text-slate-900 mb-2">Scan Limit Reached</h3>
              <p className="text-sm text-slate-500 mb-6 leading-relaxed">
                You have used all <strong>{scansLimit}</strong> scans available in your current plan. To continue analyzing documents, please upgrade your package.
              </p>
              <div className="flex flex-col gap-3">
                <Link href="/dashboard/settings" className="w-full py-3 bg-sky-600 hover:bg-sky-700 text-white font-bold rounded-xl transition-all shadow-sm text-center">
                  Upgrade Package Now
                </Link>
                <button onClick={() => setShowUpgradeModal(false)} className="w-full py-3 bg-slate-100 hover:bg-slate-200 text-slate-700 font-bold rounded-xl transition-all">
                  Cancel
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
