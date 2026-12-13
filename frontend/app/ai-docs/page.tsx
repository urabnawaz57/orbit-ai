"use client";
import React, { useState, useEffect, useRef, ChangeEvent, DragEvent } from "react";
import { UploadCloud, FileText, X, CheckCircle2, AlertCircle, Loader2, FileBox, Package, ShieldAlert } from "lucide-react";
import { createBrowserClient } from "@supabase/ssr";
import CombinedAnalysisPanel from "@/components/CombinedAnalysisPanel";

type FileType = "invoice" | "pl" | "bl";
type Status = "idle" | "uploading" | "success" | "error";
interface FileState { invoice: File | null; pl: File | null; bl: File | null; }
interface AnalysisResult { overall: string; compliance: any[]; cross_match: any; risk_score: number; }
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

const EMPTY_PDF_B64 = "JVBERi0xLjQKMSAwIG9iago8PCAvVHlwZSAvQ2F0YWxvZyAvUGFnZXMgMiAwIFIgPj4KZW5kb2JqCjIgMCBvYmoKPDwgL1R5cGUgL1BhZ2VzIC9LaWRzIFszIDAgUl0gL0NvdW50IDEgPj4KZW5kb2JqCjMgMCBvYmoKPDwgL1R5cGUgL1BhZ2UgL1BhcmVudCAyIDAgUiAvTWVkaWFCb3ggWzAgMCA2MTIgNzkyXSA+PgplbmRvYmoKeHJlZgowIDQKMDAwMDAwMDAwMCA2NTUzNSBmIAowMDAwMDAwMDA5IDAwMDAwIG4gCjAwMDAwMDAwNTggMDAwMDAgbiAKMDAwMDAwMDExNSAwMDAwMCBuIAp0cmFpbGVyCjw8IC9TaXplIDQgL1Jvb3QgMSAwIFIgPj4Kc3RhcnR4cmVmCjE5MAolJUVPRgo=";
const blankPdf = () => new File([Uint8Array.from(atob(EMPTY_PDF_B64), (c) => c.charCodeAt(0))], "not-provided.pdf", { type: "application/pdf" });

const FileUploadBox: React.FC<FileUploadBoxProps> = ({
  type, title, icon: Icon, isActive, file, status,
  onDragOver, onDragLeave, onDrop, onFileChange, onRemove,
}) => {
  return (
    <div
      onDragOver={(e) => onDragOver(e, type)}
      onDragLeave={onDragLeave}
      onDrop={(e) => onDrop(e, type)}
      className={`relative flex items-center min-h-[84px] sm:min-h-[210px] p-3 sm:p-8 rounded-xl border-2 border-dashed transition-all duration-200 sm:flex-col sm:justify-center ${isActive ? "border-sky-500 bg-sky-50" : file ? "border-emerald-300 bg-emerald-50/30" : "border-slate-300 bg-white hover:bg-slate-50 hover:border-sky-400"}`}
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
        <div className="pointer-events-none flex w-full items-center gap-3 sm:flex-col sm:gap-0">
          <div className={`shrink-0 rounded-full p-3 sm:p-4 sm:mb-4 transition-colors ${isActive ? "bg-sky-100 text-sky-600" : "bg-slate-100 text-slate-500"}`}>
            <Icon size={22} className="sm:hidden" />
            <Icon size={32} className="hidden sm:block" />
          </div>
          <div className="min-w-0 flex-1 sm:w-full sm:flex-none">
            <h3 className="truncate text-sm font-bold text-slate-700 sm:mb-1 sm:text-center">{title}</h3>
            <p className="text-xs text-slate-500 sm:text-center">Click or drag file here</p>
            <p className="mt-0.5 text-[10px] uppercase tracking-wider text-slate-400 sm:mt-2 sm:text-center">PDF, JPG, PNG · Max 10MB</p>
          </div>
          <UploadCloud className="h-5 w-5 shrink-0 text-slate-300 sm:hidden" />
        </div>
      ) : (
        <div className="pointer-events-none z-20 flex w-full items-center gap-3 sm:flex-col">
          <div className="shrink-0 rounded-full bg-emerald-100 p-3 text-emerald-600 sm:mb-4 sm:p-4">
            <CheckCircle2 size={22} className="sm:hidden" />
            <CheckCircle2 size={32} className="hidden sm:block" />
          </div>
          <div className="min-w-0 flex-1 sm:w-full sm:flex-none">
            <h3 className="truncate text-sm font-bold text-slate-800 sm:mb-1 sm:text-center">{file.name}</h3>
            <p className="text-xs font-medium text-emerald-600 sm:text-center">Ready for analysis</p>
          </div>
          <button
            onClick={(e) => { e.preventDefault(); e.stopPropagation(); onRemove(type); }}
            className="pointer-events-auto flex shrink-0 items-center gap-1 rounded-full bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-600 transition-colors hover:bg-rose-100"
          >
            <X size={14} /> <span className="hidden sm:inline">Remove</span>
          </button>
        </div>
      )}
    </div>
  );
};

export default function AIDocsPage() {
  const [files, setFiles] = useState<FileState>({ invoice: null, pl: null, bl: null });
  const [status, setStatus] = useState<Status>("idle");
  const [progress, setProgress] = useState<number>(0);
  const [errorMessage, setErrorMessage] = useState<string>("");
  const [resultData, setResultData] = useState<AnalysisResult | null>(null);
  const [pdfBase64, setPdfBase64] = useState<string | null>(null);
  const [dragActive, setDragActive] = useState<FileType | null>(null);
  const [lcMode, setLcMode] = useState<"auto"|"on"|"off">("auto");
  const abortControllerRef = useRef<AbortController | null>(null);
  const uploadedCount = [files.invoice, files.pl, files.bl].filter(Boolean).length;
  const canAnalyze = uploadedCount >= 2 && status !== "uploading";

  useEffect(() => {
    return () => { if (abortControllerRef.current) abortControllerRef.current.abort(); };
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
  const handleDragOver = (e: DragEvent<HTMLDivElement>, type: FileType) => { e.preventDefault(); e.stopPropagation(); setDragActive(type); };
  const handleDragLeave = (e: DragEvent<HTMLDivElement>) => { e.preventDefault(); e.stopPropagation(); setDragActive(null); };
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
    if (prog < 80) return "Checking Deterministic Rules...";
    return "Generating tamper-proof PDF...";
  };

  const handleAnalyze = async () => {
    if (uploadedCount < 2) return;
    setStatus("uploading"); setProgress(10); setErrorMessage(""); setResultData(null); setPdfBase64(null);
    const supabase = createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
    const { data: { session } } = await supabase.auth.getSession();
    const token = session?.access_token;
    const formData = new FormData();
    formData.append("invoice", files.invoice || blankPdf());
    formData.append("packing_list", files.pl || blankPdf());
    formData.append("bill_of_lading", files.bl || blankPdf());
    formData.append("destination_country", "US");
    formData.append("lc_mode", lcMode);
    abortControllerRef.current = new AbortController();
    try {
      const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      const headers: any = {};
      if (token) headers["Authorization"] = `Bearer ${token}`;
      const res = await fetch(`${backendUrl}/api/ai-trade-integration/pipeline/stream`, {
        method: "POST",
        headers: headers,
        body: formData,
        signal: abortControllerRef.current.signal,
      });
      if (!res.ok) {
        let errDetail = `HTTP Error ${res.status}: ${res.statusText}`;
        try {
          const errJson = await res.json();
          const d = errJson?.detail;
          if (typeof d === "string") errDetail = d;
          else if (Array.isArray(d)) errDetail = d.map((x: any) => x?.msg || JSON.stringify(x)).join("; ");
          else if (d) errDetail = JSON.stringify(d);
        } catch (e) {}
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
              if (parsed.error) { setErrorMessage(parsed.error); setStatus("error"); return; }
              if (parsed.progress !== undefined) setProgress(parsed.progress);
              if (parsed.status === "done" && parsed.result) {
                finalResult = parsed.result as AnalysisResult;
                if (parsed.FINAL_PDF_BASE64) setPdfBase64(parsed.FINAL_PDF_BASE64);
              }
            } catch (e) { console.error("SSE Parse Error:", e); }
          }
        }
      }
      if (finalResult) { setProgress(100); setResultData(finalResult); setStatus("success"); }
      else throw new Error("Analysis completed but no result data was returned.");
    } catch (err: any) {
      if (err.name === "AbortError") return;
      setErrorMessage(err.message || "An unexpected network error occurred.");
      setStatus("error");
    }
  };

  if (status === "success" && resultData) {
    return (
      <div className="p-4 sm:p-6 lg:p-8 pb-24 sm:pb-8 max-w-7xl mx-auto">
        <CombinedAnalysisPanel result={resultData} pdfBase64={pdfBase64} onReset={() => { setStatus("idle"); setFiles({ invoice: null, pl: null, bl: null }); setResultData(null); setProgress(0); }} />
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 py-6 sm:py-12 px-4 sm:px-6 lg:px-8 pb-24 sm:pb-12">
      <div className="max-w-5xl mx-auto">
        <div className="mb-5 sm:mb-8 text-center sm:text-left">
          <h1 className="text-2xl sm:text-3xl font-extrabold text-slate-900 tracking-tight">AI Document Analysis</h1>
          <p className="mt-2 text-slate-500 text-sm sm:text-base">Upload trade documents for AI extraction and cross-matching.</p>
        </div>
        <div className="bg-white rounded-2xl shadow-sm border border-slate-200 overflow-hidden">
          <div className="p-4 sm:p-8">
            {status === "error" && (
              <div className="mb-6 p-4 bg-rose-50 border border-rose-200 rounded-xl flex items-start gap-3 animate-in fade-in">
                <AlertCircle className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
                <div><h4 className="text-sm font-bold text-rose-800">Error: {errorMessage}</h4></div>
              </div>
            )}
            <div className="mb-6 flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-3">
              <ShieldAlert className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
              <p className="text-xs leading-5 text-amber-800">
                <span className="font-bold">Match each slot:</span> Commercial Invoice &rarr; Invoice, Packing List &rarr; Packing List, Bill of Lading &rarr; B/L. A document in the wrong slot produces an invalid report; FalcTrust is not liable for mis-uploaded files.
              </p>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 sm:gap-6 mb-6 sm:mb-8">
              <FileUploadBox type="invoice" title="Commercial Invoice" icon={FileText} isActive={dragActive === "invoice"} file={files.invoice} status={status} onDragOver={handleDragOver} onDragLeave={handleDragLeave} onDrop={handleDrop} onFileChange={handleFileChange} onRemove={removeFile} />
              <FileUploadBox type="pl" title="Packing List" icon={Package} isActive={dragActive === "pl"} file={files.pl} status={status} onDragOver={handleDragOver} onDragLeave={handleDragLeave} onDrop={handleDrop} onFileChange={handleFileChange} onRemove={removeFile} />
              <FileUploadBox type="bl" title="Bill of Lading" icon={FileBox} isActive={dragActive === "bl"} file={files.bl} status={status} onDragOver={handleDragOver} onDragLeave={handleDragLeave} onDrop={handleDrop} onFileChange={handleFileChange} onRemove={removeFile} />
            </div>
            {status === "uploading" && (
              <div className="mb-6 sm:mb-8 p-4 bg-slate-50 border border-slate-200 rounded-xl">
                <div className="flex justify-between items-center mb-2">
                  <span className="text-sm font-semibold text-sky-700 flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" /> {getLoadingText(progress)}</span>
                  <span className="text-sm font-bold text-sky-700 tabular-nums">{progress}%</span>
                </div>
                <div className="w-full bg-slate-200 rounded-full h-2 overflow-hidden"><div className="bg-sky-600 h-2 rounded-full transition-all duration-300" style={{ width: `${progress}%` }}></div></div>
              </div>
            )}
            <div className="flex flex-col gap-3 pt-4 border-t border-slate-100 sm:flex-row sm:items-center">
              <span className="text-xs font-bold text-slate-500 tabular-nums">{uploadedCount}/3 ready{uploadedCount < 2 ? " — need 2" : ""}</span>
              <div className="flex items-center gap-3 sm:ml-auto">
                <button onClick={handleAnalyze} disabled={!canAnalyze} className={`flex flex-1 sm:flex-none items-center justify-center gap-2 px-6 sm:px-8 py-3.5 rounded-xl font-bold text-sm shadow-sm transition-all ${!canAnalyze ? "bg-slate-300 text-slate-500 cursor-not-allowed" : "bg-sky-600 hover:bg-sky-700 text-white"}`}>
                  {status === "uploading" ? (<><Loader2 className="w-5 h-5 animate-spin" />Processing...</>) : (<><UploadCloud className="w-5 h-5" />Analyze Documents</>)}
                </button>
                <button onClick={() => { setFiles({ invoice: null, pl: null, bl: null }); setErrorMessage(""); }} className="shrink-0 px-4 py-3.5 text-slate-500 hover:text-slate-800 text-sm font-semibold">Clear All</button>
              </div>
            </div>
            <p className="mt-4 text-xs text-slate-500">By clicking "Analyze Documents" you agree to our <a href="/terms" className="text-sky-600 font-semibold underline">Terms of Service</a>, <a href="/privacy" className="text-sky-600 font-semibold underline">Privacy Policy</a> and <a href="/disclaimer" className="text-sky-600 font-semibold underline">Disclaimer</a>. Documents are processed automatically on our servers and deleted immediately after analysis.</p>
          </div>
        </div>
      </div>
    </div>
  );
}