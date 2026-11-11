import React from "react";

interface LogoProps {
  isLight?: boolean; // Prop to switch text color
}

export default function Logo({ isLight = false }: LogoProps) {
  return (
    <div className="flex items-center gap-2.5">
      <svg width="36" height="36" viewBox="0 0 36 36" fill="none" xmlns="http://www.w3.org/2000/svg" className="shrink-0 w-8 h-8 sm:w-9 sm:h-9">
        <defs>
          <linearGradient id="orbitGradient" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stopColor="#0284c7" />
            <stop offset="100%" stopColor="#4f46e5" />
          </linearGradient>
        </defs>
        <circle cx="18" cy="18" r="11" stroke="url(#orbitGradient)" strokeWidth="3.5" />
        <ellipse cx="18" cy="18" rx="17" ry="6" stroke="url(#orbitGradient)" strokeWidth="2" transform="rotate(-35 18 18)" />
        <circle cx="18" cy="18" r="4" fill="url(#orbitGradient)" />
      </svg>
      <span className={`text-xl sm:text-2xl font-extrabold tracking-tight ${isLight ? "text-slate-900" : "text-white"}`}>
        ORBIT <span className="text-sky-500">AI</span>
      </span>
    </div>
  );
}
