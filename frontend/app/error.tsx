"use client";
import { AlertTriangle, RefreshCw } from "lucide-react";
export default function Error({ reset }: { reset: () => void }) {
  return (<div className="flex h-full items-center justify-center min-h-[400px]"><div className="bg-white p-8 rounded-2xl border text-center max-w-md"><AlertTriangle className="w-12 h-12 text-rose-600 mx-auto mb-4" /><h2 className="text-2xl font-bold mb-2">Something went wrong</h2><button onClick={() => reset()} className="mt-4 px-6 py-3 bg-sky-600 text-white font-bold rounded-xl flex items-center justify-center gap-2 w-full"><RefreshCw className="w-4 h-4" /> Try Again</button></div></div>);
}
