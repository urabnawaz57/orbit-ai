"use client";

import React, { useEffect } from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";

export default function Error({ error, reset }: { error: Error & { digest?: string }; reset: () => void; }) {
  useEffect(() => {
    console.error("Application Error Boundary Caught:", error);
  }, [error]);

  return (
    <div className="flex h-full w-full items-center justify-center min-h-[400px]">
      <div className="bg-white p-8 rounded-2xl shadow-sm border border-slate-200 text-center max-w-md animate-in fade-in zoom-in-95 duration-200">
        <div className="mx-auto w-12 h-12 bg-rose-100 text-rose-600 rounded-full flex items-center justify-center mb-4">
          <AlertTriangle className="w-6 h-6" />
        </div>
        <h2 className="text-2xl font-bold text-slate-800 mb-2">Something went wrong</h2>
        <p className="text-slate-500 mb-6 text-sm">An unexpected error occurred. Our team has been notified.</p>
        <button onClick={() => reset()} className="w-full flex items-center justify-center gap-2 px-6 py-3 bg-sky-600 hover:bg-sky-700 text-white font-bold rounded-xl transition-colors shadow-sm">
          <RefreshCw className="w-4 h-4" /> Try Again
        </button>
      </div>
    </div>
  );
}
