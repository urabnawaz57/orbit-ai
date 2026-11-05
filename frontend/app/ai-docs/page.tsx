"use client";

import React, { useState, useEffect, useRef, ChangeEvent, DragEvent } from "react";
import { UploadCloud, FileText, X, CheckCircle2, AlertCircle, Loader2, FileBox, Package } from "lucide-react";

// --- STRICT TYPESCRIPT INTERFACES ---
type FileType = "invoice" | "pl" | "bl";
type Status = "idle" | "uploading" | "success" | "error";

interface FileState {
  invoice: File | null;
  pl: File | null;
  bl: File | null;
}

interface AnalysisResult {
  overall: string;
  compliance: any[];
  cross_match: any;
  risk_score: number;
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

// --- EXTRACTED FILE UPLOAD BOX COMPONENT ---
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
  const [resultData, setResultData] = useState<AnalysisResult | null>(null);
  const [dragActive, setDragActive] = useState<FileType | null>(null);

  const abortControllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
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

  const handleAnalyze = async () => {
    if (!files.invoice || !files.pl || !files.bl) return;
    setStatus("uploading"); setProgress(0); setErrorMessage(""); setResultData(null);

    const formData = new FormData();
    formData.append("invoice", files.invoice);
    formData.append("packing_list", files.pl);
    formData.append("bill_of_lading", files.bl);
    formData.append("destination_country", country);

    abortControllerRef.current = new AbortController();

    try {
      const backendUrl = process.env.NEXT_PUBLIC_API_URL || "https://orbit-ai-2j6f.onrender.com";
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
      let finalResult: AnalysisResult | null = null;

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
              if (parsed.error) {
                setErrorMessage(parsed.error); setStatus("error"); return;
              }
              if (parsed.progress !== undefined) setProgress(parsed.progress);
              if (parsed.status === "done" && parsed.result) {
                finalResult = parsed.result as AnalysisResult;
              }
            } catch (e) { console.error("SSE JSON Parse Error on chunk:", e); }
          }
        }
      }

      if (finalResult) {
        setProgress(100); setResultData(finalResult); setStatus("success");
      } else {
        throw new Error("Analysis completed but no result data was returned.");
      }

    } catch (err: any) {
      if (err.name === "AbortError") { console.log("Fetch aborted by user."); return; }
      setErrorMessage(err.message || "An unexpected network error occurred.");
      setStatus("error");
    }
  };

  if (status === "success" && resultData) {
    return (
      <div className="p-8 max-w-7xl mx-auto">
        <div className="bg-emerald-50 border border-emerald-200 p-8 rounded-2xl text-center shadow-sm">
          <CheckCircle2 className="w-16 h-16 text-emerald-500 mx-auto mb-4" />
          <h2 className="text-2xl font-bold text-emerald-800 mb-2">Analysis Complete!</h2>
          <p className="text-emerald-600 mb-6">Your documents have been successfully processed.</p>
          <button onClick={() => { setStatus("idle"); setFiles({ invoice: null, pl: null, bl: null }); setResultData(null); setProgress(0); }}
            className="px-6 py-2.5 bg-emerald-600 hover:bg-emerald-700 text-white font-semibold rounded-xl transition-colors shadow-sm">
            Analyze New Documents
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 py-12 px-4 sm:px-6 lg:px-8">
      <div className="max-w-5xl mx-auto">
        <div className="mb-8 text-center sm:text-left">
          <h1 className="text-3xl font-extrabold text-slate-900 tracking-tight">AI Document Analysis</h1>
          <p className="mt-2 text-slate-500 text-sm sm:text-base">Upload Commercial Invoice, Packing List, and Bill of Lading for strict UCP 600 compliance screening.</p>
        </div>

        <div className="bg-white rounded-2xl shadow-sm border border-slate-200 overflow-hidden">
          <div className="p-6 sm:p-8">
            <div className="mb-8 max-w-sm">
              <label className="block text-sm font-semibold text-slate-700 mb-2">Destination Country (Customs Rules)</label>
              <select value={country} onChange={(e) => setCountry(e.target.value)} disabled={status === "uploading"}
                className="w-full px-4 py-3 border border-slate-300 rounded-xl text-sm bg-slate-50 focus:bg-white focus:ring-2 focus:ring-sky-500 focus:border-sky-500 outline-none transition-all">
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
                  <span className="text-sm font-semibold text-sky-700 flex items-center gap-2">
                    <Loader2 className="w-4 h-4 animate-spin" /> {getLoadingText(progress)}
                  </span>
                  <span className="text-sm font-bold text-sky-700">{progress}%</span>
                </div>
                <div className="w-full bg-slate-200 rounded-full h-2.5 overflow-hidden">
                  <div className="bg-sky-600 h-2.5 rounded-full transition-all duration-300 ease-out" style={{ width: `${progress}%` }}></div>
                </div>
              </div>
            )}

            <div className="flex items-center justify-between pt-4 border-t border-slate-100">
              <p className="text-xs text-slate-500 max-w-md hidden sm:block">By clicking Analyze, you agree that documents are processed strictly via secure compliance rules.</p>
              <button onClick={handleAnalyze} disabled={!files.invoice || !files.pl || !files.bl || status === "uploading"}
                className={`w-full sm:w-auto px-8 py-3.5 rounded-xl font-bold text-sm shadow-sm transition-all flex items-center justify-center gap-2 ${!files.invoice || !files.pl || !files.bl || status === "uploading" ? "bg-slate-300 text-slate-500 cursor-not-allowed" : "bg-sky-600 hover:bg-sky-700 text-white hover:shadow-md"}`}>
                {status === "uploading" ? (<><Loader2 className="w-5 h-5 animate-spin" />Processing...</>) : (<><UploadCloud className="w-5 h-5" />Analyze Documents</>)}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
