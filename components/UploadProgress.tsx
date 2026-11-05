// File: frontend/components/UploadProgress.tsx
// Purpose: SSE-based 7-stage progress display
// Version: 1.0.0

"use client";

const STAGES = [
  { id: 1, label: "Uploading documents" },
  { id: 2, label: "Extracting text (OCR)" },
  { id: 3, label: "Detecting languages" },
  { id: 4, label: "Sanctions screening" },
  { id: 5, label: "Checking HS codes" },
  { id: 6, label: "Validating UCP 600" },
  { id: 7, label: "Ready" },
];

export interface ProgressState {
  stage: number;
  progress: number;
  message: string;
  status: "running" | "done" | "error";
}

interface Props {
  state: ProgressState | null;
}

export default function UploadProgress({ state }: Props) {
  if (!state) return null;
  const { stage, progress, status, message } = state;

  return (
    <div className="mt-6 bg-white border border-slate-200 rounded-2xl p-5 sm:p-6">
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-sm font-semibold text-slate-900">
          {status === "done" ? "Analysis Complete" : status === "error" ? "Analysis Failed" : "Analyzing..."}
        </h3>
        <span className="text-sm font-bold text-sky-600">{progress}%</span>
      </div>

      <div className="h-2 bg-slate-100 rounded-full overflow-hidden mb-5">
        <div
          className={"h-full transition-all duration-300 " + (status === "error" ? "bg-rose-500" : status === "done" ? "bg-emerald-500" : "bg-sky-500")}
          style={{ width: progress + "%" }}
        />
      </div>

      <ul className="space-y-2">
        {STAGES.map((s) => {
          const isDone = s.id < stage || (s.id === stage && status === "done");
          const isCurrent = s.id === stage && status === "running";
          return (
            <li key={s.id} className={"flex items-center gap-3 text-sm " + (isDone ? "text-slate-700" : isCurrent ? "text-sky-700 font-medium" : "text-slate-400")}>
              <span className={"flex-shrink-0 w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold " + (isDone ? "bg-emerald-100 text-emerald-700" : isCurrent ? "bg-sky-100 text-sky-700 animate-pulse" : "bg-slate-100 text-slate-400")}>
                {isDone ? "\u2713" : s.id}
              </span>
              <span className="flex-1">{s.label}</span>
            </li>
          );
        })}
      </ul>

      {message && (
        <div className={"mt-4 text-xs rounded-lg p-3 " + (status === "error" ? "bg-rose-50 text-rose-700" : status === "done" ? "bg-emerald-50 text-emerald-700" : "bg-slate-50 text-slate-600")}>
          {message}
        </div>
      )}
    </div>
  );
}