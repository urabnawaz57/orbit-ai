"use client";
import React, { useState, useEffect, useRef, ChangeEvent, DragEvent } from "react";
import { UploadCloud, FileText, X, CheckCircle2, AlertCircle, Loader2, ShieldAlert } from "lucide-react";
import { createBrowserClient } from "@supabase/ssr";
import CombinedAnalysisPanel from "@/components/CombinedAnalysisPanel";

type Status = "idle" | "uploading" | "success" | "error";
type DocTag = "invoice" | "packing_list" | "bl" | "awb" | "lc" | "customs_declaration" | "certificate_of_origin" | "insurance_certificate" | "";

interface UploadedFile {
  id: string;
  file: File;
  tag: DocTag;
  pages: number | null;
}
interface AnalysisResult { overall: string; compliance: any[]; cross_match: any; risk_score: number; }

const TAG_LABEL: Record<DocTag, string> = {
  invoice: "Commercial Invoice",
  packing_list: "Packing List",
  bl: "Bill of Lading",
  awb: "Air Waybill",
  lc: "Letter of Credit (L/C)",
  customs_declaration: "Goods Declaration (GD)",
  certificate_of_origin: "Certificate of Origin",
  insurance_certificate: "Insurance Policy / Certificate",
  "": "Select document type",
};
const TAG_BADGE: Record<DocTag, string> = {
  invoice: "bg-sky-50 text-sky-700 border-sky-200",
  packing_list: "bg-emerald-50 text-emerald-700 border-emerald-200",
  bl: "bg-indigo-50 text-indigo-700 border-indigo-200",
  awb: "bg-violet-50 text-violet-700 border-violet-200",
  lc: "bg-amber-50 text-amber-700 border-amber-200",
  customs_declaration: "bg-orange-50 text-orange-700 border-orange-200",
  certificate_of_origin: "bg-teal-50 text-teal-700 border-teal-200",
  insurance_certificate: "bg-rose-50 text-rose-700 border-rose-200",
  "": "bg-white text-slate-600 border-slate-300",
};
const TAG_OPTIONS: DocTag[] = ["", "invoice", "packing_list", "bl", "awb", "lc", "customs_declaration", "certificate_of_origin", "insurance_certificate"];
const MAX_FILES = 6;
const MIN_FILES = 3;

const uid = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 9)}`;

function detectTag(name: string): DocTag {
  const n = (name || "").toLowerCase();
  if (/(^|[^a-z])(inv|invoice)([^a-z]|$)/.test(n) || n.includes("invoice")) return "invoice";
  if (n.includes("packing") || n.includes("packlist") || /(^|[^a-z])pl([^a-z]|$)/.test(n)) return "packing_list";
  if (n.includes("letter of credit") || n.includes("credit") || /(^|[^a-z])lc([^a-z]|$)/.test(n)) return "lc";
  if (n.includes("air waybill") || n.includes("airwaybill") || /(^|[^a-z])awb([^a-z]|$)/.test(n)) return "awb";
  if (n.includes("bill of lading") || /(^|[^a-z])(bl|bol)([^a-z]|$)/.test(n)) return "bl";
  if (n.includes("certificate of origin") || /(^|[^a-z])coo([^a-z]|$)/.test(n)) return "certificate_of_origin";
  if (n.includes("insurance") || n.includes("marine cover") || n.includes("cargo cover")) return "insurance_certificate";
  if (n.includes("goods declaration") || n.includes("customs declaration") || /(^|[^a-z])gd([^a-z]|$)/.test(n)) return "customs_declaration";
  return "";
}

function fmtSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

async function estimatePages(file: File): Promise<number | null> {
  try {
    if (file.type === "application/pdf" || /\.pdf$/i.test(file.name)) {
      const buf = await file.arrayBuffer();
      const txt = new TextDecoder("latin1").decode(buf);
      const m = txt.match(/\/Type\s*\/Page[^s]/g);
      if (m && m.length > 0) return m.length;
      const c = txt.match(/\/Count\s+(\d+)/);
      if (c) return parseInt(c[1], 10) || null;
      return null;
    }
    if (file.type.startsWith("image/")) return 1;
    return null;
  } catch {
    return null;
  }
}

export default function AIDocsPage() {
  const [files, setFiles] = useState<UploadedFile[]>([]);
  const [status, setStatus] = useState<Status>("idle");
  const [progress, setProgress] = useState<number>(0);
  const [errorMessage, setErrorMessage] = useState<string>("");
  const [limitMessage, setLimitMessage] = useState<string>("");
  const [resultData, setResultData] = useState<AnalysisResult | null>(null);
  const [pdfBase64, setPdfBase64] = useState<string | null>(null);
  const [dragActive, setDragActive] = useState<boolean>(false);
  const abortControllerRef = useRef<AbortController | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const uploadedCount = files.length;
  const hasLC = files.some((f) => f.tag === "lc");
  const canAnalyze = uploadedCount >= MIN_FILES && uploadedCount <= MAX_FILES &&
    files.every((file) => file.tag !== "") && status !== "uploading";

  useEffect(() => {
    return () => { if (abortControllerRef.current) abortControllerRef.current.abort(); };
  }, []);

  const counterText =
    uploadedCount < MIN_FILES
      ? `${uploadedCount}/${MAX_FILES} files — minimum ${MIN_FILES} required`
      : `${uploadedCount} files ready (${hasLC ? "L/C Mode Enabled" : "Standard Shipment"})`;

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

  const addFiles = (list: FileList | File[]) => {
    const incoming = Array.from(list);
    setLimitMessage("");
    setErrorMessage("");
    const next: UploadedFile[] = [];
    let blocked = false;
    for (const file of incoming) {
      if (files.length + next.length >= MAX_FILES) { blocked = true; break; }
      if (!validateFile(file)) continue;
      next.push({ id: uid(), file, tag: detectTag(file.name), pages: null });
    }
    if (blocked) setLimitMessage(`Maximum ${MAX_FILES} documents per analysis batch — extra file(s) were not added.`);
    if (next.length) {
      setFiles((prev) => [...prev, ...next]);
      if (status === "error") setStatus("idle");
      next.forEach((u) => {
        estimatePages(u.file).then((p) => {
          setFiles((prev) => prev.map((x) => (x.id === u.id ? { ...x, pages: p } : x)));
        });
      });
    }
  };

  const retag = (id: string, tag: DocTag) => {
    setFiles((prev) => prev.map((x) => (x.id === id ? { ...x, tag } : x)));
  };

  const removeFile = (id: string) => {
    setFiles((prev) => prev.filter((x) => x.id !== id));
    setLimitMessage("");
    if (status === "error") setStatus("idle");
  };

  const clearAll = () => {
    setFiles([]);
    setErrorMessage("");
    setLimitMessage("");
    if (status === "error") setStatus("idle");
  };

  const handleDragOver = (e: DragEvent<HTMLDivElement>) => { e.preventDefault(); e.stopPropagation(); setDragActive(true); };
  const handleDragLeave = (e: DragEvent<HTMLDivElement>) => { e.preventDefault(); e.stopPropagation(); setDragActive(false); };
  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault(); e.stopPropagation(); setDragActive(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) addFiles(e.dataTransfer.files);
  };
  const handleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) addFiles(e.target.files);
    e.target.value = "";
  };

  const getLoadingText = (prog: number) => {
    if (prog < 20) return "Uploading secure documents...";
    if (prog < 50) return "Running OCR Extraction...";
    if (prog < 80) return "Checking Deterministic Rules...";
    return "Generating tamper-proof PDF...";
  };

  const handleAnalyze = async () => {
    if (!canAnalyze) return;
    setStatus("uploading"); setProgress(10); setErrorMessage(""); setResultData(null); setPdfBase64(null);
    const supabase = createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
    const { data: { session } } = await supabase.auth.getSession();
    const token = session?.access_token;

    const formData = new FormData();
    for (const uploaded of files) {
      formData.append("documents", uploaded.file, uploaded.file.name);
      formData.append("document_tags", uploaded.tag);
    }
    formData.append("destination_country", "US");
    formData.append("lc_mode", hasLC ? "on" : "auto");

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
        <CombinedAnalysisPanel result={resultData} pdfBase64={pdfBase64} onReset={() => { setStatus("idle"); setFiles([]); setResultData(null); setProgress(0); setLimitMessage(""); }} />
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
                <AlertCircle className="w-5 h-5 text-rose-600 shrink-0 mt-1" />
                <div> <h4 className="text-sm font-bold text-rose-800">Error: {errorMessage}</h4> </div>
              </div>
            )}

            <div className="mb-6 flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-3">
              <ShieldAlert className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
              <p className="text-xs leading-5 text-amber-800">
                <span className="font-bold">Upload 3–6 documents in one drop: </span>
                Select the exact type for every file: Commercial Invoice, Packing List, Bill of Lading, Air Waybill, Letter of Credit,
                Goods Declaration (GD), Certificate of Origin, or Insurance Policy / Certificate. No document is analyzed until every type is selected.
              </p>
            </div>

            {/* Unified Smart Multi-File Dropzone */}
            <div
              role="button"
              tabIndex={0}
              aria-label="Upload shipment documents"
              onClick={() => inputRef.current?.click()}
              onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); inputRef.current?.click(); } }}
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
              onDrop={handleDrop}
              className={`relative rounded-xl border-2 border-dashed transition-colors duration-200 cursor-pointer focus:outline-none focus:ring-2 focus:ring-sky-200 ${
                dragActive ? "border-sky-400 bg-sky-50/60" : "border-slate-300 bg-white hover:border-sky-300 hover:bg-slate-50/60"
              } ${files.length ? "p-4 sm:p-6" : "p-8 sm:p-12"}`}
            >
              <input
                ref={inputRef}
                type="file"
                multiple
                accept=".pdf,.jpg,.jpeg,.png"
                onChange={handleFileChange}
                className="hidden"
              />

              {files.length === 0 ? (
                <div className="pointer-events-none flex flex-col items-center text-center gap-3">
                  <div className="rounded-full border border-slate-200 bg-slate-50 p-3">
                    <UploadCloud size={26} className="text-slate-500" strokeWidth={1.6} />
                  </div>
                  <div>
                    <h3 className="text-sm font-semibold text-slate-800">Drop your shipment documents here</h3>
                    <p className="mt-1 text-xs text-slate-500">or click to browse — PDF, JPG, PNG · max 10MB per file</p>
                    <p className="mt-2 text-[11px] uppercase tracking-wider text-slate-400">
                      3–6 documents · Invoice · Packing List · B/L or AWB · optional L/C / GD / Certificate of Origin
                    </p>
                  </div>
                </div>
              ) : (
                <div className="pointer-events-none flex flex-col items-center gap-1.5 py-1">
                  <UploadCloud size={20} className="text-slate-400" strokeWidth={1.6} />
                  <p className="text-xs text-slate-500">Drop more documents or click to browse</p>
                </div>
              )}

              {files.length > 0 && (
                <ul className="mt-4 space-y-2" onClick={(e) => e.stopPropagation()}>
                  {files.map((f) => (
                    <li key={f.id} className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 bg-white px-3 py-2 sm:flex-nowrap">
                      <FileText size={16} className="shrink-0 text-slate-400" strokeWidth={1.6} />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium text-slate-800">{f.file.name}</p>
                        <p className="text-[11px] text-slate-500">
                          {fmtSize(f.file.size)}
                          {f.pages ? ` · ${f.pages} page${f.pages > 1 ? "s" : ""}` : ""}
                        </p>
                      </div>
                      <select
                        value={f.tag}
                        onChange={(e) => retag(f.id, e.target.value as DocTag)}
                        aria-label={`Document type for ${f.file.name}`}
                        onClick={(e) => e.stopPropagation()}
                        className={`w-full max-w-full min-w-0 basis-full sm:w-auto sm:basis-auto sm:shrink-0 rounded-md border px-2 py-1 text-[11px] font-semibold focus:outline-none focus:ring-1 focus:ring-sky-300 ${TAG_BADGE[f.tag]}`}
                      >
                        {TAG_OPTIONS.map((t) => (
                          <option key={t} value={t}>{TAG_LABEL[t]}</option>
                        ))}
                      </select>
                      <button
                        onClick={() => removeFile(f.id)}
                        aria-label={`Remove ${f.file.name}`}
                        className="self-end sm:self-auto shrink-0 rounded-full p-1 text-slate-400 transition-colors hover:bg-rose-50 hover:text-rose-600"
                      >
                        <X size={14} />
                      </button>
                    </li>
                  ))}
                </ul>
              )}

              {limitMessage && (
                <p className="mt-3 text-xs text-amber-700 pointer-events-none">{limitMessage}</p>
              )}
            </div>

            <div className="flex flex-col gap-3 pt-4 border-t border-slate-100 sm:flex-row sm:items-center mt-6">
              <span className="text-xs font-bold text-slate-500 tabular-nums">{counterText}</span>
              <div className="flex items-center gap-3 sm:ml-auto">
                <button onClick={handleAnalyze} disabled={!canAnalyze} className={`flex flex-1 sm:flex-none items-center justify-center gap-2 px-6 sm:px-8 py-3.5 rounded-xl font-bold text-sm shadow-sm transition-all ${!canAnalyze ? "bg-slate-300 text-slate-500 cursor-not-allowed" : "bg-sky-600 hover:bg-sky-700 text-white"}`}>
                  {status === "uploading" ? (<><Loader2 className="w-5 h-5 animate-spin" />Processing...</>) : (<><UploadCloud className="w-5 h-5" strokeWidth={1.8} />Analyze Documents</>)}
                </button>
                <button onClick={clearAll} className="shrink-0 px-4 py-3.5 text-slate-500 hover:text-slate-800 text-sm font-semibold">Clear All</button>
              </div>
            </div>

            {status === "uploading" && (
              <div className="mt-6 p-4 bg-slate-50 border border-slate-200 rounded-xl">
                <div className="flex justify-between items-center mb-2">
                  <span className="text-sm font-semibold text-sky-700 flex items-center gap-2"> <Loader2 className="w-4 h-4 animate-spin" /> {getLoadingText(progress)} </span>
                  <span className="text-sm font-bold text-sky-700 tabular-nums">{progress}%</span>
                </div>
                <div className="w-full bg-slate-200 rounded-full h-2 overflow-hidden"> <div className="bg-sky-600 h-2 rounded-full transition-all duration-300" style={{ width: `${progress}%` }}></div> </div>
              </div>
            )}

            <p className="mt-4 text-xs text-slate-500">By clicking "Analyze Documents" you agree to our  <a href="/terms" className="text-sky-600 font-semibold underline">Terms of Service</a>,  <a href="/privacy" className="text-sky-600 font-semibold underline">Privacy Policy</a> and  <a href="/disclaimer" className="text-sky-600 font-semibold underline">Disclaimer</a>. Documents are processed automatically on our servers and deleted immediately after analysis.</p>
          </div>
        </div>
      </div>
    </div>
  );
}