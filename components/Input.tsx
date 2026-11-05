// File: frontend/components/Input.tsx
"use client";
import { InputHTMLAttributes, forwardRef } from "react";
interface P extends InputHTMLAttributes<HTMLInputElement> { label?: string; error?: string; helper?: string; }
const Input = forwardRef<HTMLInputElement, P>(({ label, error, helper, id, className="", ...r }, ref) => {
  const iid = id || `i-${Math.random().toString(36).slice(2,9)}`;
  return <div className="space-y-1">{label && <label htmlFor={iid} className="block text-sm font-medium text-gray-700">{label}</label>}<input ref={ref} id={iid} className={`w-full rounded-md border px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-brand-500 ${error?"border-red-500":"border-gray-300"} ${className}`} {...r}/>{error && <p className="text-xs text-red-600">{error}</p>}{!error && helper && <p className="text-xs text-gray-500">{helper}</p>}</div>;
});
Input.displayName = "Input";
export default Input;