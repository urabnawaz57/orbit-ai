// File: frontend/components/DocumentUploadZone.tsx
// Purpose: Drag-drop upload zone for trade documents - international level
// Version: 1.0.0

"use client";

import { useCallback, useRef, useState } from "react";

export interface UploadedFile {
  file: File;
  preview?: string;
  progress: number;
  status: "idle" | "uploading" | "ready" | "error";
  error?: string;
}

interface Props {
  label: string;
  sublabel: string;
  icon: string;
  accept?: string;
  file: UploadedFile | null;
  onChange: (file: UploadedFile | null) => void;
  disabled?: boolean;
}

export default function DocumentUploadZone({
  label, sublabel, icon, accept = ".pdf,.jpg,.jpeg,.png",
  file, onChange, disabled,
}: Props) {
  const [dragOver, setDragOver] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const handleFiles = useCallback((files: FileList | null) => {
    if (!files || !files[0]) return;
    const f = files[0];
    const maxMB = 50;
    if (f.size > maxMB * 1024 * 1024) {
      onChange({ file: f, progress: 0, status: "error", error: `File too large (max ${maxMB}MB)` });
      return;
    }
    onChange({ file: f, progress: 100, status: "ready" });
  }, [onChange]);

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    if (disabled) return;
    handleFiles(e.dataTransfer.files);
  };

  const remove = (e: React.MouseEvent) => {
    e.stopPropagation();
    onChange(null);
    if (inputRef.current) inputRef.current.value = "";
  };

  const hasFile = !!file && file.status === "ready";
  const hasError = !!file && file.status === "error";

  return (
    <div
      onClick={() => !disabled && !hasFile && inputRef.current?.click()}
      onDragOver={(e) => { e.preventDefault(); if (!disabled && !hasFile) setDragOver(true); }}
      onDragLeave={() => setDragOver(false)}
      onDrop={onDrop}
      className={
        "relative rounded-2xl border-2 border-dashed p-5 transition-all cursor-pointer " +
        (disabled ? "opacity-50 cursor-not-allowed " : "") +
        (dragOver ? "border-sky-500 bg-sky-50 scale-[1.02] " : "") +
        (hasFile ? "border-emerald-400 bg-emerald-50/50 " : "") +
        (hasError ? "border-rose-400 bg-rose-50 " : "") +
        (!hasFile && !hasError && !dragOver ? "border-slate-300 bg-white hover:border-sky-400 hover:bg-sky-50/30 " : "")
      }
    >
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        className="hidden"
        onChange={(e) => handleFiles(e.target.files)}
        disabled={disabled}
      />

      <div className="flex items-start gap-4">
        <div className={
          "flex-shrink-0 w-12 h-12 rounded-xl flex items-center justify-center text-2xl " +
          (hasFile ? "bg-emerald-100" : hasError ? "bg-rose-100" : "bg-sky-100")
        }>
          {hasFile ? "Ã¢Å“â€¦" : hasError ? "Ã¢Å¡Â Ã¯Â¸Â" : icon}
        </div>

        <div className="flex-1 min-w-0">
          <div className="flex items-center justify-between gap-2">
            <h3 className="font-semibold text-slate-900 text-sm sm:text-base">{label}</h3>
            {hasFile && (
              <button
                onClick={remove}
                className="text-xs text-rose-600 hover:text-rose-700 font-medium"
                aria-label="Remove"
              >
                Ã¢Å“â€¢
              </button>
            )}
          </div>

          {!file && (
            <>
              <p className="text-xs sm:text-sm text-slate-500 mt-0.5">{sublabel}</p>
              <p className="text-xs text-slate-400 mt-2">
                Drag &amp; drop or <span className="text-sky-600 font-medium">browse</span>
                <span className="hidden sm:inline"> Ã¢â‚¬â€ PDF, JPG, PNG (Mobile Photos allowed) (Mobile Photos allowed) (max 25MB)</span>
              </p>
            </>
          )}

          {file && file.status === "ready" && (
            <>
              <p className="text-xs sm:text-sm text-slate-700 mt-1 truncate font-medium">
                {file.file.name}
              </p>
              <p className="text-xs text-slate-500">
                {(file.file.size / 1024).toFixed(1)} KB Ã‚Â· Ready
              </p>
            </>
          )}

          {file && file.status === "error" && (
            <p className="text-xs sm:text-sm text-rose-600 mt-1 font-medium">{file.error}</p>
          )}
        </div>
      </div>
    </div>
  );
}
